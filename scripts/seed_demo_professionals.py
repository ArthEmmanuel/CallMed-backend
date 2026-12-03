"""Seed aditiva e idempotente para o catálogo público de médicos demonstrativos.

Por padrão, apenas valida e mostra o plano. Em produção, a aplicação exige
``--apply`` e ``ENABLE_DEMO_DATA=true`` no processo Railway.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.config import load_config  # noqa: E402
from pymongo import MongoClient  # noqa: E402
from pymongo.errors import ConfigurationError, InvalidURI, PyMongoError  # noqa: E402
from services.demo_dataset import build_demo_dataset  # noqa: E402
from services.helpers import deduplicate_demo_doctors, is_hidden_professional  # noqa: E402
from services.matchmaking_service import (  # noqa: E402
    MatchmakingService,
    _normalize_match_text,
)
from services.modality import (  # noqa: E402
    ONLINE,
    PRESENCIAL,
    doctor_modalities,
    normalize_modalities,
)

DEMO_SCOPE = "callmed-professional-catalog-v1"
TARGET_DOCTORS = 30
TARGET_CLINICS = 6
LEGACY_SPECIALTY_ALIASES = {
    "Clínica Geral": "Clínica Médica",
    "Ortopedia": "Ortopedia e Traumatologia",
    "Ginecologia": "Ginecologia e Obstetrícia",
    "Endocrinologia": "Endocrinologia e Metabologia",
}
COLLECTIONS = ("clinicas", "medicos", "disponibilidades")


def _fold(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text.strip().casefold())


def _is_demo(record: dict[str, Any]) -> bool:
    if any(
        record.get(field) is True
        for field in ("isDemo", "is_demo", "demo", "perfilDemonstrativo")
    ):
        return True
    if any(
        str(record.get(field) or "").strip().casefold() == "demo"
        for field in ("origem", "dataOrigin")
    ):
        return True
    if record.get("demoCode") or record.get("demo_code"):
        return True
    crm = str(record.get("crm") or "").strip().casefold()
    email = str(record.get("email") or "").strip().casefold()
    return crm.startswith("demo-") or email.endswith("@demo.callmed.test")


def _is_legacy_demo(record: dict[str, Any]) -> bool:
    crm = str(record.get("crm") or "").strip().casefold()
    email = str(record.get("email") or "").strip().casefold()
    return crm.startswith("demo-") or email.endswith("@demo.callmed.test")


def _is_active(record: dict[str, Any]) -> bool:
    return str(record.get("status", "ativo")).strip().casefold() == "ativo"


def _record_name(record: dict[str, Any]) -> str:
    value = record.get("nome") or record.get("name")
    return str(value).strip() if value is not None else ""


def _specialty_name(record: dict[str, Any]) -> str:
    value = record.get("nome") or record.get("name") or record.get("especialidade")
    return str(value).strip() if value is not None else ""


def _record_id(record: dict[str, Any]) -> Any:
    return record.get("id", record.get("_id"))


def _active_specialties(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    active = [
        item
        for item in records
        if str(item.get("status", "ativo")).strip().casefold() == "ativo"
        and _specialty_name(item)
    ]
    return sorted(
        active,
        key=lambda item: (
            _fold(_specialty_name(item)),
            str(_record_id(item) or ""),
        ),
    )


def _specialty_index(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_name: dict[str, dict[str, Any]] = {}
    for record in _active_specialties(records):
        name = _specialty_name(record)
        if name:
            by_name.setdefault(_fold(name), record)
    for alias, canonical_name in LEGACY_SPECIALTY_ALIASES.items():
        canonical = by_name.get(_fold(canonical_name))
        if canonical is not None:
            by_name.setdefault(_fold(alias), canonical)
    return by_name


def _specialty_by_id(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        str(item["id"]): item
        for item in _active_specialties(records)
        if item.get("id") is not None
    }


def _resolve_specialty_reference(
    reference: Any,
    specialty_index: dict[str, dict[str, Any]],
    specialty_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    if isinstance(reference, dict):
        identifier = reference.get("id") or reference.get("_id")
        label = (
            reference.get("nome")
            or reference.get("name")
            or reference.get("especialidade")
        )
    else:
        identifier = reference if str(reference) in specialty_by_id else None
        label = reference if isinstance(reference, str) and identifier is None else None
    record = specialty_by_id.get(str(identifier)) if identifier is not None else None
    if record is None and isinstance(label, str):
        record = specialty_index.get(_fold(label))
    return record


def _doctor_specialty_records(
    doctor: dict[str, Any],
    specialty_index: dict[str, dict[str, Any]],
    specialty_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    references = []
    for field in ("especialidade", "especialidades", "especialidadeIds", "specialties"):
        value = doctor.get(field)
        if isinstance(value, list):
            references.extend(value)
        elif value:
            references.append(value)
    result = []
    seen = set()
    for reference in references:
        record = _resolve_specialty_reference(
            reference, specialty_index, specialty_by_id
        )
        if record is None:
            continue
        key = _fold(_specialty_name(record))
        if key and key not in seen:
            seen.add(key)
            result.append(record)
    return result


def _specialty_link_fields(
    specialty: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    name = _specialty_name(specialty)
    fields = {
        "especialidade": name,
        "especialidades": [name],
        "especialidadeIds": [specialty["id"]]
        if specialty.get("id") is not None
        else [],
        "especialidadesAdicionais": [],
    }
    if existing is not None and "specialties" in existing:
        fields["specialties"] = [name]
    return fields


def _eligible_demo_doctors(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    public = [
        item
        for item in deduplicate_demo_doctors(records)
        if _is_active(item) and _is_demo(item) and not is_hidden_professional(item)
    ]
    return public


def _source_clinic(source: dict[str, Any], slot: int, mapped_specialties: list[str]) -> dict[str, Any]:
    code = f"DEMO-CATALOG-CLI-{slot:03d}"
    record = dict(source)
    record.update(
        {
            "id": f"demo-catalog-clinic-{slot:03d}",
            "cnpj": f"DEMO-CNPJ-CALLMED-{slot:03d}",
            "especialidades": mapped_specialties,
            "isDemo": True,
            "is_demo": True,
            "origem": "demo",
            "dataOrigin": "demo",
            "perfilDemonstrativo": True,
            "demoCode": code,
            "demo_code": code,
            "demoScope": DEMO_SCOPE,
            "status": "ativo",
        }
    )
    return record


def _source_doctor(
    source: dict[str, Any],
    slot: int,
    specialty: dict[str, Any],
    clinic_ids: list[str],
    existing_names: set[str],
) -> dict[str, Any]:
    primary = _specialty_name(specialty)
    record = dict(source)
    code = f"DEMO-CATALOG-MED-{slot:03d}"
    doctor_id = f"demo-catalog-med-{slot:03d}"

    name = _record_name(record)
    if _fold(name) in existing_names:
        name = f"{name} — Perfil demonstrativo {slot:02d}"
    record.pop("usuarioId", None)
    record.pop("userId", None)
    record.pop("usuario_id", None)
    record.update(
        {
            "id": doctor_id,
            "nome": name,
            "name": name,
            "especialidade": primary,
            **_specialty_link_fields(specialty, record),
            "descricao": (
                f"Perfil demonstrativo — dados fictícios. Atendimento de "
                f"demonstração em {primary}, perfil {slot:02d}."
            ),
            "biografia": (
                f"Biografia fictícia do perfil demonstrativo {slot:02d}, "
                f"associado à especialidade {primary}."
            ),
            "formacao": [
                "Informação formativa fictícia; nenhuma credencial real verificada."
            ],
            "experiencia": "Experiência fictícia de demonstração, não verificada.",
            "isDemo": True,
            "is_demo": True,
            "origem": "demo",
            "dataOrigin": "demo",
            "perfilDemonstrativo": True,
            "demoCode": code,
            "demo_code": code,
            "demoScope": DEMO_SCOPE,
            "crmValidado": False,
            "validacaoCrm": "nao_verificado",
            "verificado": False,
            "status": "ativo",
            "publicavel": True,
        }
    )

    modalities = record.get("modalidades") or [PRESENCIAL]
    linked: list[str] = []
    if PRESENCIAL in modalities and clinic_ids:
        linked.append(clinic_ids[(slot - 1) % len(clinic_ids)])
        if slot % 2 == 0 and len(clinic_ids) > 1:
            linked.append(clinic_ids[(slot + 2) % len(clinic_ids)])
    record["clinicaIds"] = linked
    record["clinicasIds"] = linked
    record["clinicaId"] = linked[0] if linked else None
    record["clinicaNome"] = None
    record["agenda"] = _unique_agenda(slot, modalities, linked)
    return record


def _source_availabilities(
    source_records: list[dict[str, Any]],
    seeded_doctors: list[dict[str, Any]],
    clinic_ids: list[str],
) -> list[dict[str, Any]]:
    by_source_id = {
        f"demo-med-{slot:03d}": doctor
        for slot, doctor in (
            (int(record["id"].rsplit("-", 1)[-1]), record)
            for record in seeded_doctors
        )
    }
    records = []
    sequence = 0
    doctor_modality_sequence: dict[tuple[str, str], int] = {}
    for source in source_records:
        doctor = by_source_id.get(str(source.get("medicoId")))
        if doctor is None:
            continue
        sequence += 1
        doctor_slot = int(doctor["id"].rsplit("-", 1)[-1])
        doctor_key = str(doctor["id"])
        modality = str(source.get("modalidade"))
        sequence_key = (doctor_key, modality)
        modality_slot = doctor_modality_sequence.get(sequence_key, 0)
        doctor_modality_sequence[sequence_key] = modality_slot + 1
        start = (
            8 * 60
            + ((doctor_slot - 1) % 16) * 30
            + (180 if modality == ONLINE else 0)
            + modality_slot * 60
            + 30
        )
        hour = _clock(start)
        end = _clock(start + 30)
        clinic_id = None
        if modality == PRESENCIAL:
            linked = doctor.get("clinicaIds") or []
            if linked:
                clinic_id = linked[0]
            elif clinic_ids:
                clinic_id = clinic_ids[(doctor_slot - 1) % len(clinic_ids)]
        code = f"DEMO-CATALOG-DISP-{doctor_slot:03d}-{sequence:03d}"
        records.append(
            {
                **source,
                "id": f"demo-catalog-disp-{doctor_slot:03d}-{sequence:03d}",
                "medicoId": doctor["id"],
                "profissionalId": doctor["id"],
                "clinicaId": clinic_id,
                "horaInicial": hour,
                "horarioInicial": hour,
                "horaFinal": end,
                "horarioFinal": end,
                "isDemo": True,
                "is_demo": True,
                "origem": "demo",
                "dataOrigin": "demo",
                "demoCode": code,
                "demo_code": code,
                "demoScope": DEMO_SCOPE,
            }
        )
    return records


def _missing(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _legacy_candidates(doctors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates = [
        item
        for item in doctors
        if _is_legacy_demo(item)
        and (
            item.get("demoScope") in (None, "")
            or (
                item.get("demoScope") == DEMO_SCOPE
                and str(item.get("demoCode") or "").startswith(
                    "DEMO-CATALOG-LEGACY-MED-"
                )
            )
        )
    ]
    return sorted(candidates, key=lambda item: str(_record_id(item)))


def _clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _unique_agenda(
    slot: int, modalities: list[str], clinic_ids: list[Any]
) -> dict[str, Any]:
    base = 8 * 60 + ((slot - 1) % 16) * 30
    days = [str(day) for day in range(1, 6) if day != ((slot - 1) % 5) + 1]
    if slot % 2:
        days.append("6")
    weekly = {day: [{"inicio": _clock(base), "fim": _clock(base + 180)}] for day in days}
    online_weekly = {
        day: [{"inicio": _clock(base + 180), "fim": _clock(base + 360)}]
        for day in days
    }
    entries = []
    if PRESENCIAL in modalities and clinic_ids:
        for clinic_id in clinic_ids:
            entries.append(
                {
                    "clinicaId": clinic_id,
                    "modalidade": PRESENCIAL,
                    "duracaoConsultaMinutos": 30 if slot % 2 else 45,
                    "fusoHorario": "America/Sao_Paulo",
                    "horariosSemana": weekly,
                    "bloqueios": [],
                }
            )
    if ONLINE in modalities:
        entries.append(
            {
                "clinicaId": None,
                "modalidade": ONLINE,
                "duracaoConsultaMinutos": 30,
                "fusoHorario": "America/Sao_Paulo",
                "horariosSemana": online_weekly,
                "bloqueios": [],
            }
        )
    return {"porClinica": entries}


def _legacy_profile_updates(
    doctors: list[dict[str, Any]],
    clinic_records: list[dict[str, Any]],
    specialty_assignments: dict[str, dict[str, Any]],
    today: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    candidates = _legacy_candidates(doctors)
    duplicates: dict[str, list[dict[str, Any]]] = {}
    for doctor in candidates:
        name = _fold(_record_name(doctor))
        if name:
            duplicates.setdefault(name, []).append(doctor)
    duplicate_updates: dict[str, str] = {}
    for group in duplicates.values():
        if len(group) < 2:
            continue
        for ordinal, doctor in enumerate(group[1:], start=2):
            duplicate_updates[str(_record_id(doctor))] = (
                f"{_record_name(doctor)} (Perfil demonstrativo {ordinal})"
            )

    clinic_by_id = {
        str(_record_id(item)): item for item in clinic_records if _record_id(item) is not None
    }
    profile_updates = []
    availability_records = []
    cities = ("Recife", "Olinda", "Paulista", "Jaboatão dos Guararapes", "Camaragibe", "São Lourenço da Mata")

    for index, doctor in enumerate(candidates):
        identifier = _record_id(doctor)
        slot = index + 1
        specialty_record = specialty_assignments.get(str(identifier))
        canonical_specialty = (
            _specialty_name(specialty_record)
            if specialty_record
            else str(doctor.get("especialidade") or "Especialidade demonstrativa")
        )

        current_modalities = normalize_modalities(
            doctor.get("modalidades") or doctor.get("modalidade")
        )
        modalities = current_modalities or (
            [PRESENCIAL],
            [ONLINE],
            [PRESENCIAL, ONLINE],
        )[(slot - 1) % 3]
        current_clinic_ids = doctor.get("clinicaIds") or doctor.get("clinicasIds") or []
        if isinstance(current_clinic_ids, (str, int)):
            current_clinic_ids = [current_clinic_ids]
        clinic_id = doctor.get("clinicaId")
        if clinic_id is None and current_clinic_ids:
            clinic_id = current_clinic_ids[0]
        if PRESENCIAL in modalities and clinic_id is None and clinic_records:
            clinic_id = _record_id(clinic_records[(slot - 1) % len(clinic_records)])
        linked_clinics = list(current_clinic_ids)
        if PRESENCIAL in modalities and clinic_id is not None and not linked_clinics:
            linked_clinics = [clinic_id]

        city = cities[(slot - 1) % len(cities)]
        updates: dict[str, Any] = {}
        marker_fields = {
            "isDemo": True,
            "is_demo": True,
            "origem": "demo",
            "dataOrigin": "demo",
            "perfilDemonstrativo": True,
            "demoCode": f"DEMO-CATALOG-LEGACY-MED-{slot:03d}",
            "demo_code": f"DEMO-CATALOG-LEGACY-MED-{slot:03d}",
            "demoScope": DEMO_SCOPE,
        }
        for field, value in marker_fields.items():
            if _missing(doctor.get(field)):
                updates[field] = value
        if specialty_record:
            for field, value in _specialty_link_fields(
                specialty_record, doctor
            ).items():
                if doctor.get(field) != value:
                    updates[field] = value
            if _fold(doctor.get("especialidade")) != _fold(canonical_specialty):
                updates["descricao"] = (
                    f"Perfil demonstrativo — dados fictícios. Atendimento em "
                    f"{canonical_specialty} na região de {city}; apresentação "
                    f"fictícia de catálogo, perfil {slot:02d}."
                )
                updates["biografia"] = (
                    f"Biografia fictícia de demonstração para {canonical_specialty}."
                )
        if doctor.get("crmValidado") is not False:
            updates["crmValidado"] = False
        if doctor.get("verificado") is not False:
            updates["verificado"] = False
        if _fold(doctor.get("validacaoCrm")) != _fold("nao_verificado"):
            updates["validacaoCrm"] = "nao_verificado"
        display_name = duplicate_updates.get(str(identifier))
        if display_name:
            if _missing(doctor.get("nomeOriginalDemo")):
                updates["nomeOriginalDemo"] = _record_name(doctor)
            for field in ("nome", "name"):
                if field in doctor:
                    updates[field] = display_name
            if "nome" not in doctor and "name" not in doctor:
                updates["nome"] = display_name
        elif _missing(doctor.get("name")) and _record_name(doctor):
            updates["name"] = _record_name(doctor)
        if _missing(doctor.get("descricao")):
            updates["descricao"] = (
                f"Perfil demonstrativo — dados fictícios. Atendimento em "
                f"{canonical_specialty} na região de {city}; apresentação fictícia "
                f"de catálogo, perfil {slot:02d}."
            )
        if _missing(doctor.get("biografia")):
            updates["biografia"] = (
                f"Biografia fictícia de demonstração para atendimento em {canonical_specialty}."
            )
        for field, value in (
            ("modalidades", modalities),
            ("modalidade", modalities),
            ("cidade", city),
            ("estado", "PE"),
        ):
            if _missing(doctor.get(field)):
                updates[field] = value
        if _missing(doctor.get("localizacao")):
            updates["localizacao"] = f"Atendimento demonstrativo, {city}"
        if _missing(doctor.get("clinicaId")) and clinic_id is not None:
            updates["clinicaId"] = clinic_id
        if _missing(doctor.get("clinicaIds")) and linked_clinics:
            updates["clinicaIds"] = linked_clinics
        if _missing(doctor.get("clinicasIds")) and linked_clinics:
            updates["clinicasIds"] = linked_clinics
        if _missing(doctor.get("clinicaNome")) and clinic_id is not None:
            updates["clinicaNome"] = _record_name(clinic_by_id.get(str(clinic_id), {}))
        if _missing(doctor.get("agenda")):
            updates["agenda"] = _unique_agenda(slot, modalities, linked_clinics)
        if _missing(doctor.get("publicavel")):
            updates["publicavel"] = True
        if updates:
            profile_updates.append(
                {
                    "_id": doctor.get("_id"),
                    "id": identifier,
                    "demoCode": doctor.get("demoCode")
                    or marker_fields["demoCode"],
                    "fields": updates,
                }
            )

        stable_key = hashlib.sha256(str(identifier).encode("utf-8")).hexdigest()[:12]
        for sequence in range(2):
            appointment_day = today + timedelta(days=2 + ((slot * 3 + sequence * 7) % 24))
            for modality in modalities:
                start = (
                    8 * 60
                    + ((slot - 1) % 16) * 30
                    + (180 if modality == ONLINE else 0)
                    + sequence * 60
                    + 30
                )
                hour = _clock(start)
                end = _clock(start + 30)
                clinic_for_slot = clinic_id if modality == PRESENCIAL else None
                code = f"DEMO-CATALOG-DISP-LEGACY-{stable_key}-{sequence:02d}-{modality[:1]}"
                availability_records.append(
                    {
                        "id": code.lower().replace("demo-", "demo-", 1),
                        "medicoId": identifier,
                        "profissionalId": identifier,
                        "clinicaId": clinic_for_slot,
                        "data": appointment_day.isoformat(),
                        "dia": appointment_day.isoformat(),
                        "horaInicial": hour,
                        "horaFinal": end,
                        "horarioInicial": hour,
                        "horarioFinal": end,
                        "modalidade": modality,
                        "modalidades": [modality],
                        "status": "disponivel",
                        "situacao": "disponivel",
                        "isDemo": True,
                        "is_demo": True,
                        "origem": "demo",
                        "dataOrigin": "demo",
                        "demoCode": code,
                        "demo_code": code,
                        "demoScope": DEMO_SCOPE,
                    }
                )
    return profile_updates, availability_records


def _preflight_record(collection, record: dict[str, Any]) -> None:
    code = record["demoCode"]
    existing_code = collection.find_one({"demoCode": code})
    if existing_code is not None and existing_code.get("demoScope") != DEMO_SCOPE:
        raise RuntimeError(f"Conflito de código demonstrativo: {code}")
    existing_id = collection.find_one({"id": record["id"]})
    if existing_id is not None:
        if existing_id.get("demoCode") != code or existing_id.get("demoScope") != DEMO_SCOPE:
            raise RuntimeError(f"Conflito de identificador: {record['id']}")


def _catalog_doctor_slot(doctor: dict[str, Any]) -> int:
    code = str(doctor.get("demoCode") or doctor.get("demo_code") or "").upper()
    match = re.fullmatch(r"DEMO-CATALOG-MED-(\d{3})", code)
    if match is None:
        raise RuntimeError("Perfil do catálogo demonstrativo sem código estável.")
    return int(match.group(1))


def _specialty_coverage(
    doctors: list[dict[str, Any]],
    specialty_records: list[dict[str, Any]],
) -> dict[str, Any]:
    active = _active_specialties(specialty_records)
    by_name = {
        _normalize_match_text(_specialty_name(item)): item for item in active
    }
    by_id = {
        str(_record_id(item)): item
        for item in active
        if _record_id(item) is not None
    }
    rows = {
        _normalize_match_text(_specialty_name(item)): {
            "especialidade": _specialty_name(item),
            "validos": 0,
            "presencial": 0,
            "online": 0,
            "ambas": 0,
        }
        for item in active
    }
    service = object.__new__(MatchmakingService)
    eligible = 0
    for doctor in doctors:
        matches = MatchmakingService._doctor_specialties(
            service, doctor, by_name, by_id
        )
        matches = {
            _normalize_match_text(name)
            for name in matches
            if _normalize_match_text(name) in rows
        }
        if not matches:
            continue
        eligible += 1
        modalities = doctor_modalities(doctor)
        for key in matches:
            row = rows[key]
            row["validos"] += 1
            if PRESENCIAL in modalities:
                row["presencial"] += 1
            if ONLINE in modalities:
                row["online"] += 1
            if PRESENCIAL in modalities and ONLINE in modalities:
                row["ambas"] += 1
    matrix = sorted(
        rows.values(),
        key=lambda item: (
            _normalize_match_text(item["especialidade"]),
            item["especialidade"],
        ),
    )
    uncovered = [item["especialidade"] for item in matrix if item["validos"] == 0]
    return {
        "especialidades_ativas": len(active),
        "especialidades_com_profissionais": len(matrix) - len(uncovered),
        "especialidades_com_presencial": sum(
            item["presencial"] > 0 for item in matrix
        ),
        "especialidades_com_online": sum(item["online"] > 0 for item in matrix),
        "especialidades_com_ambas_modalidades": sum(
            item["presencial"] > 0 and item["online"] > 0 for item in matrix
        ),
        "profissionais_elegiveis": eligible,
        "sem_profissionais": uncovered,
        "precisam_segundo_profissional": [
            item["especialidade"] for item in matrix if item["validos"] < 2
        ],
        "sem_presencial": [
            item["especialidade"] for item in matrix if item["presencial"] == 0
        ],
        "sem_online": [
            item["especialidade"] for item in matrix if item["online"] == 0
        ],
        "matriz": matrix,
    }


def _build_specialty_assignments(
    demo_doctors: list[dict[str, Any]],
    specialty_records: list[dict[str, Any]],
    source_doctors: list[dict[str, Any]],
    new_slots: list[int],
) -> dict[str, Any]:
    active = _active_specialties(specialty_records)
    if not active:
        raise RuntimeError("O catálogo não possui especialidades ativas.")
    active_keys = [_normalize_match_text(_specialty_name(item)) for item in active]
    if len(set(active_keys)) != len(active_keys):
        raise RuntimeError("O catálogo possui nomes de especialidade ativos duplicados.")

    exact_by_name = {
        _normalize_match_text(_specialty_name(item)): item for item in active
    }
    by_id = _specialty_by_id(active)
    active_by_key = {
        _normalize_match_text(_specialty_name(item)): item for item in active
    }
    legacy = _legacy_candidates(demo_doctors)
    legacy_ids = {str(_record_id(item)) for item in legacy}
    seed_owned = [
        item
        for item in demo_doctors
        if item.get("demoScope") == DEMO_SCOPE
        and str(item.get("demoCode") or item.get("demo_code") or "")
        .upper()
        .startswith("DEMO-CATALOG-MED-")
    ]
    seed_slots = [_catalog_doctor_slot(item) for item in seed_owned]
    if len(seed_slots) != len(set(seed_slots)):
        raise RuntimeError("Há códigos de médicos demonstrativos duplicados.")
    seed_ids = {str(_record_id(item)) for item in seed_owned}
    other = [
        item
        for item in demo_doctors
        if str(_record_id(item)) not in legacy_ids
        and str(_record_id(item)) not in seed_ids
    ]

    members: dict[str, list[dict[str, Any]]] = {
        key: [] for key in active_keys
    }
    for doctor in other:
        resolved = _doctor_specialty_records(doctor, exact_by_name, by_id)
        if not resolved:
            raise RuntimeError(
                "Perfil demonstrativo fora do escopo da seed não possui "
                "especialidade ativa reconhecida."
            )
        for record in resolved:
            members[_normalize_match_text(_specialty_name(record))].append(doctor)

    specialty_index = _specialty_index(active)
    mutable_profiles = []
    for index, doctor in enumerate(legacy):
        persisted_modalities = normalize_modalities(
            doctor.get("modalidades") or doctor.get("modalidade")
        )
        modalities = (
            set(doctor_modalities(doctor))
            if persisted_modalities
            else set(
                ([PRESENCIAL], [ONLINE], [PRESENCIAL, ONLINE])[index % 3]
            )
        )
        mutable_profiles.append(
            {
                "kind": "legacy",
                "record": doctor,
                "slot": None,
                "code": str(
                    doctor.get("demoCode")
                    or doctor.get("demo_code")
                    or f"DEMO-CATALOG-LEGACY-MED-{index + 1:03d}"
                ),
                "identity": f"legacy:{_record_id(doctor)}",
                "modalities": modalities,
            }
        )
    for doctor in seed_owned:
        mutable_profiles.append(
            {
                "kind": "catalog",
                "record": doctor,
                "slot": _catalog_doctor_slot(doctor),
                "code": str(doctor.get("demoCode") or doctor.get("demo_code") or ""),
                "identity": f"catalog:{_record_id(doctor)}",
                "modalities": set(doctor_modalities(doctor)),
            }
        )

    existing_seed_slots = set(seed_slots)
    if existing_seed_slots.intersection(new_slots):
        raise RuntimeError("Os identificadores planejados colidem com a seed existente.")
    for slot in new_slots:
        if slot < 1 or slot > len(source_doctors):
            raise RuntimeError("Perfil-fonte demonstrativo inexistente.")
        source = source_doctors[slot - 1]
        mutable_profiles.append(
            {
                "kind": "new",
                "record": None,
                "slot": slot,
                "code": f"DEMO-CATALOG-MED-{slot:03d}",
                "identity": f"new:{slot}",
                "modalities": set(doctor_modalities(source)),
            }
        )
    if len({item["identity"] for item in mutable_profiles}) != len(mutable_profiles):
        raise RuntimeError("Há identificadores de perfil demonstrativo duplicados.")

    ordered_keys = sorted(
        active_by_key,
        key=lambda key: (key, _specialty_name(active_by_key[key])),
    )
    uncovered = [key for key in ordered_keys if not members[key]]
    if len(uncovered) > len(mutable_profiles):
        raise RuntimeError(
            "A quantidade de perfis demonstrativos é insuficiente para "
            "cobrir todas as especialidades ativas."
        )

    def profile_order(profile):
        return (profile["code"].casefold(), profile["identity"])

    by_modality = {
        "both": sorted(
            (
                item
                for item in mutable_profiles
                if PRESENCIAL in item["modalities"] and ONLINE in item["modalities"]
            ),
            key=profile_order,
        ),
        "presencial": sorted(
            (
                item
                for item in mutable_profiles
                if item["modalities"] == {PRESENCIAL}
            ),
            key=profile_order,
        ),
        "online": sorted(
            (
                item
                for item in mutable_profiles
                if item["modalities"] == {ONLINE}
            ),
            key=profile_order,
        ),
    }
    categorized = {
        item["identity"]
        for profiles in by_modality.values()
        for item in profiles
    }
    if len(categorized) != len(mutable_profiles):
        raise RuntimeError("Há perfil demonstrativo sem modalidade reconhecida.")

    seed_assignments_by_id: dict[str, dict[str, Any]] = {}
    seed_assignments_by_slot: dict[int, dict[str, Any]] = {}
    legacy_assignments: dict[str, dict[str, Any]] = {}
    profile_assignments: dict[str, str] = {}

    def assign(profile, key):
        specialty = active_by_key[key]
        if profile["kind"] == "legacy":
            legacy_assignments[str(_record_id(profile["record"]))] = specialty
        elif profile["kind"] == "catalog":
            seed_assignments_by_id[str(_record_id(profile["record"]))] = specialty
        else:
            seed_assignments_by_slot[profile["slot"]] = specialty
        profile_assignments[profile["identity"]] = key
        members[key].append(
            profile["record"]
            if profile["record"] is not None
            else source_doctors[profile["slot"] - 1]
        )

    both_base_count = min(len(by_modality["both"]), len(uncovered))
    for profile, key in zip(by_modality["both"][:both_base_count], uncovered):
        assign(profile, key)
    remaining_categories = uncovered[both_base_count:]
    extra_count = len(mutable_profiles) - len(uncovered)
    pair_count = min(
        extra_count,
        len(remaining_categories),
        len(by_modality["presencial"]),
        len(by_modality["online"]),
    )
    for index in range(pair_count):
        category = remaining_categories[index]
        assign(by_modality["presencial"][index], category)
        assign(by_modality["online"][index], category)

    base_categories = remaining_categories[pair_count:]
    used_profiles = set(profile_assignments)
    remaining_profiles = sorted(
        (
            item
            for item in mutable_profiles
            if item["identity"] not in used_profiles
        ),
        key=lambda item: (
            0 if item["modalities"] == {PRESENCIAL} else
            1 if item["modalities"] == {ONLINE} else 2,
            *profile_order(item),
        ),
    )
    for profile, key in zip(remaining_profiles, base_categories):
        assign(profile, key)

    used_profiles = set(profile_assignments)
    extra_profiles = sorted(
        (
            item
            for item in mutable_profiles
            if item["identity"] not in used_profiles
        ),
        key=profile_order,
    )
    for profile in extra_profiles:
        target_key = min(
            ordered_keys,
            key=lambda key: (
                -len(
                    {
                        modality
                        for member in members[key]
                        for modality in doctor_modalities(member)
                    }
                    | profile["modalities"]
                )
                + len(
                    {
                        modality
                        for member in members[key]
                        for modality in doctor_modalities(member)
                    }
                ),
                len(members[key]),
                key,
            ),
        )
        assign(profile, target_key)

    if len(profile_assignments) != len(mutable_profiles):
        raise RuntimeError("Nem todos os perfis demonstrativos foram distribuídos.")

    moved_legacy = []
    for doctor in legacy:
        doctor_id = str(_record_id(doctor))
        target = legacy_assignments[doctor_id]
        current = _doctor_specialty_records(doctor, specialty_index, by_id)
        current_key = (
            _normalize_match_text(_specialty_name(current[0])) if current else None
        )
        target_key = _normalize_match_text(_specialty_name(target))
        if current_key != target_key:
            moved_legacy.append(
                {
                    "id": doctor_id,
                    "demoCode": doctor.get("demoCode"),
                    "from": _specialty_name(current[0]) if current else None,
                    "to": _specialty_name(target),
                }
            )

    return {
        "active_specialties": active,
        "legacy_by_id": legacy_assignments,
        "seed_by_id": seed_assignments_by_id,
        "seed_by_slot": seed_assignments_by_slot,
        "moved_legacy": moved_legacy,
        "seed_profile_count": len(seed_owned) + len(new_slots),
        "profiles_with_both_modalities": sum(
            len(item["modalities"]) == 2 for item in mutable_profiles
        ),
        "profiles_presential_only": sum(
            item["modalities"] == {PRESENCIAL} for item in mutable_profiles
        ),
        "profiles_online_only": sum(
            item["modalities"] == {ONLINE} for item in mutable_profiles
        ),
    }


def build_plan(database, today: date | None = None) -> dict[str, Any]:
    source = build_demo_dataset(today)
    existing_doctors = list(database["medicos"].find({}))
    existing_clinics = list(database["clinicas"].find({}))
    existing_specialties = list(database["especialidades"].find({}))

    active_demo_doctors = _eligible_demo_doctors(existing_doctors)
    existing_demo_clinics = [
        clinic
        for clinic in existing_clinics
        if _is_demo(clinic) and _is_active(clinic) and _record_id(clinic) is not None
    ]
    doctors_to_add = max(0, TARGET_DOCTORS - len(active_demo_doctors))
    clinics_to_add = max(0, TARGET_CLINICS - len(existing_demo_clinics))
    active_specialties = _active_specialties(existing_specialties)
    specialty_names = [_specialty_name(item) for item in active_specialties]
    new_slots = list(
        range(len(active_demo_doctors) + 1, len(active_demo_doctors) + doctors_to_add + 1)
    )
    specialty_assignments = _build_specialty_assignments(
        active_demo_doctors,
        active_specialties,
        source["medicos"],
        new_slots,
    )

    clinic_sources = source["clinicas"]
    clinics = []
    for slot in range(len(existing_demo_clinics) + 1, len(existing_demo_clinics) + clinics_to_add + 1):
        clinic_index = (slot - 1) % len(clinic_sources)
        clinics.append(
            _source_clinic(
                clinic_sources[clinic_index],
                slot,
                specialty_names,
            )
        )

    clinic_ids = [
        str(_record_id(clinic))
        for clinic in existing_demo_clinics
    ] + [record["id"] for record in clinics]
    legacy_updates, legacy_availabilities = _legacy_profile_updates(
        active_demo_doctors,
        [*existing_demo_clinics, *clinics],
        specialty_assignments["legacy_by_id"],
        today or date.today(),
    )
    catalog_updates = []
    for doctor in active_demo_doctors:
        doctor_id = str(_record_id(doctor))
        specialty = specialty_assignments["seed_by_id"].get(doctor_id)
        if specialty is None:
            continue
        fields = _specialty_link_fields(specialty, doctor)
        if _fold(doctor.get("especialidade")) != _fold(_specialty_name(specialty)):
            slot = _catalog_doctor_slot(doctor)
            fields.update(
                {
                    "descricao": (
                        f"Perfil demonstrativo — dados fictícios. Atendimento de "
                        f"demonstração em {_specialty_name(specialty)}, perfil {slot:02d}."
                    ),
                    "biografia": (
                        f"Biografia fictícia do perfil demonstrativo {slot:02d}, "
                        f"associado à especialidade {_specialty_name(specialty)}."
                    ),
                }
            )
        fields = {
            field: value
            for field, value in fields.items()
            if doctor.get(field) != value
        }
        if fields:
            catalog_updates.append(
                {
                    "_id": doctor.get("_id"),
                    "id": _record_id(doctor),
                    "demoCode": doctor.get("demoCode"),
                    "fields": fields,
                }
            )

    all_names = {_fold(_record_name(record)) for record in existing_doctors if _record_name(record)}
    doctors = []
    for slot in new_slots:
        source_record = source["medicos"][slot - 1]
        doctor = _source_doctor(
            source_record,
            slot,
            specialty_assignments["seed_by_slot"][slot],
            clinic_ids,
            all_names,
        )
        all_names.add(_fold(_record_name(doctor)))
        doctors.append(doctor)

    source_doctor_ids = {
        f"demo-med-{slot:03d}"
        for slot in range(len(active_demo_doctors) + 1, len(active_demo_doctors) + doctors_to_add + 1)
    }
    source_availabilities = [
        item for item in source["disponibilidades"]
        if str(item.get("medicoId")) in source_doctor_ids
    ]
    availabilities = _source_availabilities(source_availabilities, doctors, clinic_ids)
    availabilities.extend(legacy_availabilities)

    for collection_name, records in (
        ("clinicas", clinics),
        ("medicos", doctors),
        ("disponibilidades", availabilities),
    ):
        for record in records:
            _preflight_record(database[collection_name], record)
    insert_counts = {
        collection_name: sum(
            1
            for record in records
            if database[collection_name].find_one(
                {"demoCode": record["demoCode"]}
            ) is None
        )
        for collection_name, records in (
            ("clinicas", clinics),
            ("medicos", doctors),
            ("disponibilidades", availabilities),
        )
    }
    for record in legacy_updates:
        existing = database["medicos"].find_one({"_id": record["_id"]})
        if (
            existing is None
            or not _is_legacy_demo(existing)
            or existing.get("demoScope") not in (None, "", DEMO_SCOPE)
        ):
            raise RuntimeError("Perfil legado mudou de origem; seed cancelada.")
        for field in ("demoCode", "id"):
            value = record["fields"].get(field)
            if value is not None:
                conflict = database["medicos"].find_one({field: value})
                if conflict is not None and str(conflict.get("_id")) != str(record["_id"]):
                    raise RuntimeError(f"Conflito em campo de perfil legado: {field}")
    for record in catalog_updates:
        existing = database["medicos"].find_one({"_id": record["_id"]})
        if (
            existing is None
            or existing.get("demoScope") != DEMO_SCOPE
            or existing.get("demoCode") != record["demoCode"]
        ):
            raise RuntimeError("Perfil do catálogo mudou de origem; seed cancelada.")

    projected_doctors = []
    updates_by_object_id = {
        str(item["_id"]): item["fields"]
        for item in [*legacy_updates, *catalog_updates]
    }
    for existing in existing_doctors:
        projected = dict(existing)
        projected.update(updates_by_object_id.get(str(existing.get("_id")), {}))
        projected_doctors.append(projected)
    projected_doctors.extend(doctors)
    projected_demo = _eligible_demo_doctors(projected_doctors)
    coverage_before = _specialty_coverage(
        active_demo_doctors, active_specialties
    )
    coverage_after = _specialty_coverage(projected_demo, active_specialties)
    if coverage_after["sem_profissionais"]:
        raise RuntimeError(
            "A distribuição planejada deixa especialidades ativas sem profissional."
        )
    if coverage_after["profissionais_elegiveis"] != len(projected_demo):
        raise RuntimeError(
            "Há perfil demonstrativo que não será reconhecido pelo matchmaking."
        )
    projected_demo_names = [
        _fold(_record_name(item)) for item in projected_demo if _record_name(item)
    ]
    if len(projected_demo_names) != len(set(projected_demo_names)):
        raise RuntimeError("Nomes demonstrativos duplicados permanecem após o plano.")
    incomplete = [
        item
        for item in projected_demo
        if not (
            _record_name(item)
            and (item.get("especialidade") or item.get("especialidades"))
            and (item.get("descricao") or item.get("biografia"))
            and (item.get("modalidades") or item.get("modalidade"))
            and item.get("cidade")
            and item.get("estado")
            and (item.get("agenda") or item.get("disponibilidades"))
        )
    ]
    if incomplete:
        raise RuntimeError(
            f"{len(incomplete)} perfil(is) demonstrativo(s) continuariam incompletos."
        )
    clinic_ids_all = {
        str(_record_id(item))
        for item in [*existing_clinics, *clinics]
        if _record_id(item) is not None
    }
    doctor_ids_all = {
        str(_record_id(item))
        for item in [*existing_doctors, *doctors]
        if _record_id(item) is not None
    }
    broken_doctor_clinics = sum(
        1
        for doctor in projected_demo
        for clinic_id in (
            doctor.get("clinicaIds")
            or doctor.get("clinicasIds")
            or ([doctor["clinicaId"]] if doctor.get("clinicaId") is not None else [])
        )
        if str(clinic_id) not in clinic_ids_all
    )
    broken_availability_links = sum(
        1
        for item in availabilities
        if str(item.get("medicoId")) not in doctor_ids_all
        or (
            item.get("clinicaId") is not None
            and str(item.get("clinicaId")) not in clinic_ids_all
        )
    )
    if broken_doctor_clinics or broken_availability_links:
        raise RuntimeError("O plano contém relacionamentos de clínica/profissional inválidos.")

    all_active_doctors = [
        item
        for item in deduplicate_demo_doctors(existing_doctors)
        if _is_active(item)
    ]
    existing_ids = [
        str(_record_id(item))
        for item in existing_doctors
        if _record_id(item) is not None
    ]
    duplicate_ids = len(existing_ids) - len(set(existing_ids))
    existing_names = [_fold(_record_name(item)) for item in active_demo_doctors if _record_name(item)]
    duplicate_demo_names = len(existing_names) - len(set(existing_names))
    existing_user_ids = {
        str(value) for value in database["usuarios"].distinct("id")
    }
    linked_demo_doctors = [
        doctor
        for doctor in active_demo_doctors
        if doctor.get("usuarioId") is not None
    ]
    valid_user_links = sum(
        1
        for doctor in linked_demo_doctors
        if str(doctor.get("usuarioId")) in existing_user_ids
    )
    profile_fields = {
        "name": lambda item: bool(_record_name(item)),
        "specialty": lambda item: bool(item.get("especialidade") or item.get("especialidades")),
        "description": lambda item: bool(item.get("descricao") or item.get("biografia")),
        "modality": lambda item: bool(item.get("modalidades") or item.get("modalidade")),
        "location": lambda item: bool(item.get("cidade") and item.get("estado")),
        "agenda": lambda item: bool(item.get("agenda") or item.get("disponibilidades")),
        "clinic_link": lambda item: bool(item.get("clinicaId") or item.get("clinicaIds")),
    }
    field_counts = {
        field: sum(1 for doctor in active_demo_doctors if check(doctor))
        for field, check in profile_fields.items()
    }
    complete_existing = sum(
        1
        for doctor in active_demo_doctors
        if all(
            check(doctor)
            for field, check in profile_fields.items()
            if field != "clinic_link"
        )
    )

    return {
        "database": database.name,
        "counts_before": {
            "doctors_total": len(existing_doctors),
            "doctors_active": len(all_active_doctors),
            "demo_doctors_active": len(active_demo_doctors),
            "demo_doctors_eligible": coverage_before["profissionais_elegiveis"],
            "clinics_total": len(existing_clinics),
            "demo_clinics_active": len(existing_demo_clinics),
            "specialties_total": len(existing_specialties),
            "specialties_active": len(active_specialties),
            "availability_total": database["disponibilidades"].count_documents({}),
            "demo_doctors_complete_core": complete_existing,
            "duplicate_doctor_ids": duplicate_ids,
            "duplicate_demo_doctor_names": duplicate_demo_names,
            "demo_doctor_fields_present": field_counts,
            "demo_doctor_user_links": {
                "linked": len(linked_demo_doctors),
                "valid": valid_user_links,
                "broken": len(linked_demo_doctors) - valid_user_links,
            },
            "demo_doctors_marked_crm_validated": sum(
                1
                for doctor in active_demo_doctors
                if doctor.get("crmValidado") is True
                or _fold(doctor.get("validacaoCrm")) == _fold("validado")
            ),
        },
        "target": {
            "demo_doctors": TARGET_DOCTORS,
            "demo_clinics": TARGET_CLINICS,
            "specialties_reused": len(active_specialties),
            "specialties_used_by_new_doctors": len(
                {item.get("especialidade") for item in doctors}
            ),
        },
        "coverage_before": coverage_before,
        "coverage_after": coverage_after,
        "specialty_assignments": {
            "moved_legacy": specialty_assignments["moved_legacy"],
            "catalog_profiles_to_update": [
                {
                    "id": str(item["id"]),
                    "demoCode": item["demoCode"],
                    "to": item["fields"].get("especialidade"),
                }
                for item in catalog_updates
            ],
            "legacy_profiles_to_update": [
                {
                    "id": str(item["id"]),
                    "demoCode": item["fields"].get("demoCode"),
                    "to": item["fields"].get("especialidade"),
                }
                for item in legacy_updates
                if item["fields"].get("especialidade")
            ],
        },
        "planned": {
            "medicos": doctors,
            "clinicas": clinics,
            "disponibilidades": availabilities,
            "legacy_updates": legacy_updates,
            "catalog_updates": catalog_updates,
            "legacy_availabilities": legacy_availabilities,
            "inserts": insert_counts,
        },
    }


def apply_plan(database, plan: dict[str, Any]) -> dict[str, int]:
    inserted_or_updated = {
        f"{name}_{operation}": 0
        for name in COLLECTIONS
        for operation in ("inserted", "updated")
    }
    inserted_or_updated["legacy_profiles"] = 0
    inserted_or_updated["catalog_profiles"] = 0
    for collection_name in ("clinicas", "medicos", "disponibilidades"):
        collection = database[collection_name]
        for record in plan["planned"][collection_name]:
            _preflight_record(collection, record)
            existing = collection.find_one({"demoCode": record["demoCode"]})
            document = {key: value for key, value in record.items() if key != "_id"}
            if existing is None:
                collection.insert_one(document)
                inserted_or_updated[f"{collection_name}_inserted"] += 1
            else:
                collection.replace_one({"_id": existing["_id"]}, document)
                inserted_or_updated[f"{collection_name}_updated"] += 1
    doctors = database["medicos"]
    for record in plan["planned"]["legacy_updates"]:
        existing = doctors.find_one({"_id": record["_id"]})
        if (
            existing is None
            or not _is_legacy_demo(existing)
            or existing.get("demoScope") not in (None, "", DEMO_SCOPE)
        ):
            raise RuntimeError("Perfil legado mudou de origem; atualização cancelada.")
        doctors.update_one(
            {"_id": record["_id"]},
            {"$set": record["fields"]},
        )
        inserted_or_updated["legacy_profiles"] += 1
    for record in plan["planned"]["catalog_updates"]:
        existing = doctors.find_one({"_id": record["_id"]})
        if (
            existing is None
            or existing.get("demoScope") != DEMO_SCOPE
            or existing.get("demoCode") != record["demoCode"]
        ):
            raise RuntimeError("Perfil do catálogo mudou de origem; atualização cancelada.")
        result = doctors.update_one(
            {
                "_id": record["_id"],
                "demoScope": DEMO_SCOPE,
                "demoCode": record["demoCode"],
            },
            {"$set": record["fields"]},
        )
        if result.matched_count != 1:
            raise RuntimeError("Perfil do catálogo não foi atualizado.")
        inserted_or_updated["catalog_profiles"] += 1
    return inserted_or_updated


def _summary(plan: dict[str, Any], writes: dict[str, int] | None = None) -> dict[str, Any]:
    before = plan["counts_before"]
    planned = plan["planned"]
    result = {
        "database": plan["database"],
        "before": before,
        "target": plan["target"],
        "planned": {
            "doctors": len(planned["medicos"]),
            "doctors_to_insert": planned["inserts"]["medicos"],
            "clinics": len(planned["clinicas"]),
            "clinics_to_insert": planned["inserts"]["clinicas"],
            "availabilities": len(planned["disponibilidades"]),
            "availabilities_to_insert": planned["inserts"]["disponibilidades"],
            "legacy_profiles_to_enrich": len(planned["legacy_updates"]),
            "catalog_profiles_to_update": len(planned["catalog_updates"]),
            "catalog_profile_codes": [
                item["demoCode"] for item in planned["catalog_updates"]
            ],
            "legacy_profile_codes": [
                item["demoCode"]
                for item in planned["legacy_updates"]
                if item.get("demoCode")
            ],
            "legacy_fields_to_add": sorted(
                {
                    field
                    for item in planned["legacy_updates"]
                    for field in item["fields"]
                }
            ),
            "doctor_ids": [item["id"] for item in planned["medicos"]],
            "doctor_codes": [item["demoCode"] for item in planned["medicos"]],
            "clinic_ids": [item["id"] for item in planned["clinicas"]],
            "clinic_codes": [item["demoCode"] for item in planned["clinicas"]],
            "availability_codes": [
                item["demoCode"] for item in planned["disponibilidades"]
            ],
        },
        "specialty_assignments": plan["specialty_assignments"],
        "coverage_before": plan["coverage_before"],
        "coverage_after": plan["coverage_after"],
        "after_expected": {
            "active_demo_doctors": before["demo_doctors_active"] + planned["inserts"]["medicos"],
            "eligible_demo_doctors": plan["coverage_after"]["profissionais_elegiveis"],
            "active_demo_clinics": before["demo_clinics_active"] + planned["inserts"]["clinicas"],
            "specialties_total": before["specialties_total"],
            "specialties_active": before["specialties_active"],
            "availability_total": before["availability_total"] + planned["inserts"]["disponibilidades"],
        },
        "collections_to_write": list(COLLECTIONS),
        "writes": writes,
    }
    return result


def _duplicate_seed_codes(collection) -> int:
    count = collection.count_documents({"demoScope": DEMO_SCOPE})
    codes = collection.distinct("demoCode", {"demoScope": DEMO_SCOPE})
    return count - len(codes)


def main(argv: list[str] | None = None) -> int:
    reconfigure_stdout = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure_stdout):
        reconfigure_stdout(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Seed segura de médicos demonstrativos CallMed.")
    parser.add_argument("--apply", action="store_true", help="Aplica o plano após todas as validações.")
    parser.add_argument("--json", action="store_true", help="Emite apenas contagens e IDs técnicos.")
    args = parser.parse_args(argv)

    config = load_config()
    database_name = str(config.get("DB_NAME") or "callmed").strip()
    uri = str(config.get("MONGO_URI") or "").strip()
    if not uri:
        raise RuntimeError("MONGO_URI ausente; nenhuma operação foi realizada.")
    if args.apply:
        environment = str(
            os.getenv("RAILWAY_ENVIRONMENT")
            or os.getenv("RAILWAY_ENVIRONMENT_NAME")
            or os.getenv("ENVIRONMENT")
            or ""
        ).strip().casefold()
        if environment not in {"production", "prod"}:
            raise RuntimeError("A aplicação exige contexto Railway production confirmado.")
        if os.getenv("ENABLE_DEMO_DATA", "").strip().casefold() not in {
            "true", "1", "yes", "on"
        }:
            raise RuntimeError("A aplicação exige ENABLE_DEMO_DATA=true no processo.")

    try:
        client = MongoClient(
            uri,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
            appname="callmed-demo-professional-seed",
        )
    except (ConfigurationError, InvalidURI):
        raise RuntimeError(
            "Configuração MongoDB inválida; detalhes de conexão foram omitidos."
        ) from None
    try:
        client.admin.command("ping")
        database = client[database_name]
        plan = build_plan(database)
        writes = apply_plan(database, plan) if args.apply else None
        output = _summary(plan, writes)
        if args.apply:
            if writes is None:
                raise RuntimeError("A aplicação foi solicitada sem resultado de escrita.")
            verified = build_plan(database)
            output["after_verified"] = {
                "doctors_total": verified["counts_before"]["doctors_total"],
                "doctors_active": verified["counts_before"]["doctors_active"],
                "demo_doctors_active": verified["counts_before"]["demo_doctors_active"],
                "eligible_demo_doctors": verified["counts_before"]["demo_doctors_eligible"],
                "clinics_total": verified["counts_before"]["clinics_total"],
                "active_demo_clinics": verified["counts_before"]["demo_clinics_active"],
                "specialties_total": verified["counts_before"]["specialties_total"],
                "specialties_active": verified["counts_before"]["specialties_active"],
                "specialty_coverage": verified["coverage_before"],
                "availability_total": verified["counts_before"]["availability_total"],
                "seed_owned_demo_doctors": database["medicos"].count_documents(
                    {"demoScope": DEMO_SCOPE}
                ),
                "duplicate_seed_codes": {
                    name: _duplicate_seed_codes(database[name])
                    for name in COLLECTIONS
                },
                "legacy_profiles_enriched": writes["legacy_profiles"],
                "catalog_profiles_updated": writes["catalog_profiles"],
                "demo_doctors_complete_core": verified["counts_before"]["demo_doctors_complete_core"],
                "duplicate_demo_doctor_names": verified["counts_before"]["duplicate_demo_doctor_names"],
                "seed_owned_demo_clinics": database["clinicas"].count_documents(
                    {"demoScope": DEMO_SCOPE}
                ),
                "seed_owned_availabilities": database["disponibilidades"].count_documents(
                    {"demoScope": DEMO_SCOPE}
                ),
                "duplicate_doctor_ids": verified["counts_before"]["duplicate_doctor_ids"],
                "demo_doctor_user_links": verified["counts_before"]["demo_doctor_user_links"],
                "next_run_additional_doctors": len(verified["planned"]["medicos"]),
                "next_run_additional_clinics": len(verified["planned"]["clinicas"]),
                "next_run_catalog_profile_updates": len(
                    verified["planned"]["catalog_updates"]
                ),
                "next_run_legacy_profile_updates": len(
                    verified["planned"]["legacy_updates"]
                ),
                "next_run_availability_inserts": verified["planned"]["inserts"]["disponibilidades"],
            }
        if args.json:
            print(json.dumps(output, ensure_ascii=False, indent=2))
        else:
            print(f"Banco: {output['database']}")
            print(f"Médicos elegíveis: {output['before']['demo_doctors_eligible']}")
            print(
                "Médicos para inserir: "
                f"{output['planned']['doctors_to_insert']}"
            )
            print(f"Clínicas para inserir: {output['planned']['clinics_to_insert']}")
            print(
                "Disponibilidades para inserir: "
                f"{output['planned']['availabilities_to_insert']}"
            )
            if args.apply:
                print(
                    "Médicos elegíveis após aplicação: "
                    f"{output['after_verified']['eligible_demo_doctors']}"
                )
    except (ConfigurationError, InvalidURI):
        raise RuntimeError(
            "Configuração MongoDB inválida; detalhes de conexão foram omitidos."
        ) from None
    except PyMongoError as error:
        raise RuntimeError(
            f"Falha MongoDB ({type(error).__name__}); detalhes de conexão foram omitidos."
        ) from None
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
