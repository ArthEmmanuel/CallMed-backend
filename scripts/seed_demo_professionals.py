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
from services.appointment_service import AppointmentService  # noqa: E402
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
TARGET_CLINICS = 6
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


def _specialty_link_fields(
    specialty: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    name = _specialty_name(specialty)
    specialty_id = _record_id(specialty)
    fields = {
        "especialidade": name,
        "especialidades": [name],
        "especialidadeIds": [str(specialty_id)]
        if specialty_id is not None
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


def _coverage_identity(
    specialty: dict[str, Any], modality: str
) -> tuple[str, str]:
    specialty_id = _record_id(specialty)
    if specialty_id is None:
        raise RuntimeError(
            f"Especialidade ativa sem identificador estável: {_specialty_name(specialty)}"
        )
    digest = hashlib.sha256(
        f"{type(specialty_id).__name__}:{specialty_id}".encode("utf-8")
    ).hexdigest()[:12].upper()
    suffix = "PRESENCIAL" if modality == PRESENCIAL else "ONLINE"
    return (
        f"demo-catalog-specialty-{digest.lower()}-{suffix.lower()}",
        f"DEMO-CATALOG-SPECIALTY-{digest}-{suffix}",
    )


def _coverage_agenda(slot: int, modality: str, clinic_id: Any) -> dict[str, Any]:
    start = 8 * 60 + (slot % 8) * 30
    schedule = {
        str(day): [{"inicio": _clock(start), "fim": _clock(start + 4 * 60)}]
        for day in range(1, 7)
    }
    return {
        "porClinica": [
            {
                "clinicaId": clinic_id if modality == PRESENCIAL else None,
                "modalidade": modality,
                "duracaoConsultaMinutos": 30,
                "fusoHorario": "America/Sao_Paulo",
                "horariosSemana": schedule,
                "bloqueios": [],
            }
        ]
    }


def _coverage_doctor(
    source: dict[str, Any],
    specialty: dict[str, Any],
    modality: str,
    clinic: dict[str, Any] | None,
    slot: int,
    existing_names: set[str],
) -> dict[str, Any]:
    doctor_id, code = _coverage_identity(specialty, modality)
    specialty_name = _specialty_name(specialty)
    specialty_id = _record_id(specialty)
    clinic_id = _record_id(clinic) if clinic is not None else None
    clinic_ids = (
        [clinic_id]
        if modality == PRESENCIAL and clinic_id is not None
        else []
    )
    template = dict(source)
    template["modalidades"] = [modality]
    template["modalidade"] = [modality]
    doctor = _source_doctor(
        template,
        slot,
        specialty,
        [str(identifier) for identifier in clinic_ids],
        existing_names,
    )
    name = f"{_record_name(source)} — Perfil demonstrativo {code[-12:]}"
    if _fold(name) in existing_names:
        name = f"{name} {slot:03d}"
    gender = source.get("generoProfissional")
    if not isinstance(gender, str) or not gender.strip():
        raise RuntimeError("O modelo demonstrativo não contém gênero explícito.")
    modality_label = "presencial" if modality == PRESENCIAL else "online"
    doctor.update(
        {
            "id": doctor_id,
            "nome": name,
            "name": name,
            "email": f"{doctor_id}@demo.callmed.test",
            "crm": f"DEMO-REG-{code.rsplit('-', 1)[-1]}-{slot:03d}",
            "crmValidado": False,
            "validacaoCrm": "nao_verificado",
            "verificado": False,
            "generoProfissional": gender,
            "especialidade": specialty_name,
            "especialidades": [specialty_name],
            "especialidadeIds": [str(specialty_id)]
            if specialty_id is not None
            else [],
            "especialidadesAdicionais": [],
            "descricao": (
                f"Perfil demonstrativo — dados fictícios. Atendimento "
                f"exclusivamente {modality_label} em {specialty_name}."
            ),
            "biografia": (
                f"Apresentação fictícia do perfil demonstrativo para "
                f"{specialty_name}; atendimento {modality_label}."
            ),
            "formacao": [
                "Informação fictícia de demonstração; nenhuma credencial verificada."
            ],
            "experiencia": "Perfil fictício de demonstração; não verificado.",
            "modalidades": [modality],
            "modalidade": [modality],
            "clinicaId": clinic_id if clinic_ids else None,
            "clinicaIds": clinic_ids,
            "clinicasIds": clinic_ids,
            "clinicaNome": _record_name(clinic) if clinic_ids and clinic else None,
            "agenda": _coverage_agenda(slot, modality, clinic_id),
            "demoCode": code,
            "demo_code": code,
            "demoScope": DEMO_SCOPE,
            "isDemo": True,
            "is_demo": True,
            "origem": "demo",
            "dataOrigin": "demo",
            "perfilDemonstrativo": True,
            "status": "ativo",
            "publicavel": True,
        }
    )
    if modality == PRESENCIAL and clinic_id is None:
        raise RuntimeError(
            f"Não foi possível vincular clínica demonstrativa a {specialty_name}."
        )
    return doctor


def _coverage_availabilities(
    doctor: dict[str, Any], slot: int, today: date
) -> list[dict[str, Any]]:
    modality = doctor["modalidades"][0]
    digest = hashlib.sha256(str(doctor["id"]).encode("utf-8")).hexdigest()[:12].upper()
    records = []
    for sequence in range(2):
        appointment_day = today + timedelta(days=2 + ((slot + sequence * 7) % 20))
        while appointment_day.isoweekday() == 7:
            appointment_day += timedelta(days=1)
        start = 8 * 60 + (slot % 8) * 30 + 30
        hour = _clock(start)
        end = _clock(start + 30)
        code = (
            f"DEMO-CATALOG-SPECIALTY-DISP-{digest}-"
            f"{'P' if modality == PRESENCIAL else 'O'}-{sequence + 1:02d}"
        )
        clinic_id = doctor.get("clinicaId") if modality == PRESENCIAL else None
        records.append(
            {
                "id": code.lower(),
                "medicoId": doctor["id"],
                "profissionalId": doctor["id"],
                "clinicaId": clinic_id,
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
    return records


def _availability_record_date(record: dict[str, Any]) -> date | None:
    value = str(record.get("data") or record.get("dia") or "").strip()[:10]
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _has_future_mode_availability(
    doctor: dict[str, Any],
    modality: str,
    availability_records: list[dict[str, Any]],
    clinic_records: list[dict[str, Any]],
    appointment_records: list[dict[str, Any]],
    today: date,
) -> bool:
    doctor_id = _record_id(doctor)
    if doctor_id is None:
        return False
    linked_ids = (
        doctor.get("clinicaIds")
        or doctor.get("clinicasIds")
        or ([doctor.get("clinicaId")] if doctor.get("clinicaId") is not None else [])
    )
    if not isinstance(linked_ids, list):
        linked_ids = [linked_ids]
    clinic_ids = {str(value) for value in linked_ids if value is not None}
    active_clinics = {
        str(item["id"]): item
        for item in clinic_records
        if item.get("id") is not None and _is_active(item)
    }
    matching_dates = set()
    for record in availability_records:
        record_doctor_id = (
            record.get("medicoId")
            or record.get("profissionalId")
            or record.get("doctorId")
        )
        if str(record_doctor_id) != str(doctor_id):
            continue
        if normalize_modalities(
            record.get("modalidades") or record.get("modalidade")
        ) != [modality]:
            continue
        status = _fold(record.get("status") or record.get("situacao") or "disponivel")
        if status not in {"disponivel", "available"}:
            continue
        record_date = _availability_record_date(record)
        if record_date is None or record_date <= today:
            continue
        clinic_id = record.get("clinicaId")
        if modality == PRESENCIAL:
            if (
                clinic_id is None
                or str(clinic_id) not in clinic_ids
                or str(clinic_id) not in active_clinics
            ):
                continue
        elif clinic_id is not None:
            continue
        matching_dates.add(record_date.isoformat())
    if not matching_dates:
        return False
    appointments = object.__new__(AppointmentService)
    clinics_by_id = {
        str(item["id"]): item
        for item in clinic_records
        if item.get("id") is not None
    }
    for appointment_date in sorted(matching_dates):
        result = appointments.get_availability(
            doctor_id,
            appointment_date,
            modality=modality,
            doctor_record=doctor,
            appointment_records=appointment_records,
            clinics_by_id=clinics_by_id,
        )
        if result.get("verificada") and any(
            item.get("disponivel") and item.get("modalidade") == modality
            for item in result.get("horarios", [])
        ):
            return True
    return False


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


def _preflight_record(collection, record: dict[str, Any]) -> None:
    code = record["demoCode"]
    existing_code = collection.find_one({"demoCode": code})
    if existing_code is not None and existing_code.get("demoScope") != DEMO_SCOPE:
        raise RuntimeError(f"Conflito de código demonstrativo: {code}")
    existing_id = collection.find_one({"id": record["id"]})
    if existing_id is not None:
        if existing_id.get("demoCode") != code or existing_id.get("demoScope") != DEMO_SCOPE:
            raise RuntimeError(f"Conflito de identificador: {record['id']}")


def _specialty_coverage(
    doctors: list[dict[str, Any]],
    specialty_records: list[dict[str, Any]],
    availability_records: list[dict[str, Any]] | None = None,
    clinic_records: list[dict[str, Any]] | None = None,
    appointment_records: list[dict[str, Any]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    active = _active_specialties(specialty_records)
    active_keys = [_normalize_match_text(_specialty_name(item)) for item in active]
    if len(set(active_keys)) != len(active_keys):
        raise RuntimeError("O catálogo possui nomes de especialidade ativos duplicados.")
    active_ids = [_record_id(item) for item in active]
    if any(value is None for value in active_ids) or len(
        {str(value) for value in active_ids}
    ) != len(active_ids):
        raise RuntimeError(
            "O catálogo possui identificadores ativos ausentes ou duplicados."
        )
    by_name = {
        _normalize_match_text(_specialty_name(item)): item for item in active
    }
    by_id = {str(_record_id(item)): item for item in active}
    rows = {
        key: {
            "especialidade": _specialty_name(item),
            "validos": 0,
            "presencial": 0,
            "online": 0,
            "ambas": 0,
            "presencial_exclusivo": 0,
            "online_exclusivo": 0,
            "_ids": set(),
            "_presencial_ids": set(),
            "_online_ids": set(),
        }
        for key, item in zip(active_keys, active)
    }
    availabilities = availability_records or []
    clinics = clinic_records or []
    appointments = appointment_records or []
    reference_date = today or date.today()
    matchmaking = object.__new__(MatchmakingService)
    eligible_ids = set()
    multimodal_ids = set()

    for doctor in _eligible_demo_doctors(doctors):
        identifier = _record_id(doctor)
        if identifier is None or not _record_name(doctor):
            continue
        matches = MatchmakingService._doctor_specialties(
            matchmaking, doctor, by_name, by_id
        )
        matched_keys = {
            _normalize_match_text(name)
            for name in matches
            if _normalize_match_text(name) in rows
        }
        if not matched_keys:
            continue
        doctor_key = str(identifier)
        eligible_ids.add(doctor_key)
        modalities = doctor_modalities(doctor)
        persisted_modalities = normalize_modalities(
            doctor.get("modalidades") or doctor.get("modalidade")
        )
        exclusive = (
            persisted_modalities[0]
            if len(persisted_modalities) == 1
            and modalities == persisted_modalities
            else None
        )
        if PRESENCIAL in modalities and ONLINE in modalities:
            multimodal_ids.add(doctor_key)
        future_modes = {
            mode: _has_future_mode_availability(
                doctor,
                mode,
                availabilities,
                clinics,
                appointments,
                reference_date,
            )
            for mode in modalities
        }
        for key in matched_keys:
            row = rows[key]
            row["_ids"].add(doctor_key)
            if PRESENCIAL in modalities:
                row["presencial"] += 1
            if ONLINE in modalities:
                row["online"] += 1
            if PRESENCIAL in modalities and ONLINE in modalities:
                row["ambas"] += 1
            if exclusive == PRESENCIAL and future_modes.get(PRESENCIAL):
                row["_presencial_ids"].add(doctor_key)
            if exclusive == ONLINE and future_modes.get(ONLINE):
                row["_online_ids"].add(doctor_key)

    matrix = sorted(
        rows.values(),
        key=lambda item: (
            _normalize_match_text(item["especialidade"]),
            item["especialidade"],
        ),
    )
    for row in matrix:
        row["validos"] = len(row.pop("_ids"))
        presencial_ids = row.pop("_presencial_ids")
        online_ids = row.pop("_online_ids")
        row["presencial_exclusivo"] = len(presencial_ids)
        row["online_exclusivo"] = len(online_ids)
        row["pares_com_ids_iguais"] = bool(presencial_ids & online_ids)
    uncovered = [row["especialidade"] for row in matrix if row["validos"] == 0]
    missing_presential = [
        row["especialidade"]
        for row in matrix
        if row["presencial_exclusivo"] == 0
    ]
    missing_online = [
        row["especialidade"]
        for row in matrix
        if row["online_exclusivo"] == 0
    ]
    incomplete = [
        row["especialidade"]
        for row in matrix
        if row["presencial_exclusivo"] < 1
        or row["online_exclusivo"] < 1
        or row["pares_com_ids_iguais"]
    ]
    return {
        "especialidades_ativas": len(active),
        "especialidades_com_profissionais": len(matrix) - len(uncovered),
        "especialidades_com_presencial": sum(
            row["presencial"] > 0 for row in matrix
        ),
        "especialidades_com_online": sum(row["online"] > 0 for row in matrix),
        "especialidades_com_ambas_modalidades": sum(
            row["presencial"] > 0 and row["online"] > 0 for row in matrix
        ),
        "especialidades_com_par_exclusivo": len(matrix) - len(incomplete),
        "profissionais_elegiveis": len(eligible_ids),
        "profissionais_demonstrativos_multimodais": len(multimodal_ids),
        "minimo_profissionais_necessario": 2 * len(active),
        "slots_exclusivos_faltantes": sum(
            max(0, 1 - row["presencial_exclusivo"])
            + max(0, 1 - row["online_exclusivo"])
            for row in matrix
        ),
        "sem_profissionais": uncovered,
        "sem_presencial_exclusivo": missing_presential,
        "sem_online_exclusivo": missing_online,
        "sem_par_exclusivo": incomplete,
        "precisam_segundo_profissional": incomplete,
        "sem_presencial": [
            row["especialidade"] for row in matrix if row["presencial"] == 0
        ],
        "sem_online": [
            row["especialidade"] for row in matrix if row["online"] == 0
        ],
        "matriz": matrix,
        "cobertura_completa": not incomplete,
    }


def build_plan(database, today: date | None = None) -> dict[str, Any]:
    reference_date = today or date.today()
    source = build_demo_dataset(reference_date)
    existing_doctors = list(database["medicos"].find({}))
    existing_clinics = list(database["clinicas"].find({}))
    specialties = _active_specialties(list(database["especialidades"].find({})))
    if not specialties:
        raise RuntimeError("O catálogo não possui especialidades ativas.")

    demo_doctors = _eligible_demo_doctors(existing_doctors)
    demo_ids = [_record_id(item) for item in demo_doctors]
    related_doctors = {
        "$or": [
            {"medicoId": {"$in": demo_ids}},
            {"profissionalId": {"$in": demo_ids}},
            {"doctorId": {"$in": demo_ids}},
        ]
    }
    availability = list(
        database["disponibilidades"].find(
            related_doctors,
            {
                "_id": 1,
                "id": 1,
                "medicoId": 1,
                "profissionalId": 1,
                "doctorId": 1,
                "clinicaId": 1,
                "data": 1,
                "dia": 1,
                "modalidade": 1,
                "modalidades": 1,
                "status": 1,
                "situacao": 1,
            },
        )
    )
    appointments = list(
        database["agendamentos"].find(
            {
                "$or": [
                    {"medicoId": {"$in": demo_ids}},
                    {"medico_id": {"$in": demo_ids}},
                ]
            },
            {
                "_id": 1,
                "id": 1,
                "medicoId": 1,
                "medico_id": 1,
                "data": 1,
                "hora": 1,
                "horario": 1,
                "duracaoMinutos": 1,
                "status": 1,
            },
        )
    )
    demo_clinics = [
        item
        for item in existing_clinics
        if _is_demo(item) and _is_active(item) and _record_id(item) is not None
    ]
    before = _specialty_coverage(
        existing_doctors,
        specialties,
        availability,
        existing_clinics,
        appointments,
        reference_date,
    )
    coverage_by_name = {
        _normalize_match_text(item["especialidade"]): item
        for item in before["matriz"]
    }
    missing_slots = [
        (specialty, modality)
        for specialty in specialties
        for modality, field in (
            (PRESENCIAL, "presencial_exclusivo"),
            (ONLINE, "online_exclusivo"),
        )
        if coverage_by_name[_normalize_match_text(_specialty_name(specialty))][field] == 0
    ]
    needs_in_person = any(mode == PRESENCIAL for _, mode in missing_slots)
    clinic_sources = source["clinicas"]
    clinics_to_add = (
        max(0, TARGET_CLINICS - len(demo_clinics)) if needs_in_person else 0
    )
    clinic_names = [_specialty_name(item) for item in specialties]
    clinics = [
        _source_clinic(
            clinic_sources[(slot - 1) % len(clinic_sources)],
            slot,
            clinic_names,
        )
        for slot in range(
            len(demo_clinics) + 1,
            len(demo_clinics) + clinics_to_add + 1,
        )
    ]
    available_demo_clinics = [*demo_clinics, *clinics]
    if needs_in_person and not available_demo_clinics:
        raise RuntimeError("Não foi possível preparar clínicas demonstrativas.")
    if any(_record_id(item) is None for item in available_demo_clinics):
        raise RuntimeError("Clínica demonstrativa sem identificador.")

    source_doctors = source["medicos"]
    if missing_slots and not source_doctors:
        raise RuntimeError("A seed não contém modelos demonstrativos de médicos.")
    existing_names = {
        _fold(_record_name(item))
        for item in existing_doctors
        if _record_name(item)
    }
    new_doctors = []
    new_availability = []
    slot = len(demo_doctors) + 1
    for specialty, modality in missing_slots:
        doctor_id, code = _coverage_identity(specialty, modality)
        if (
            database["medicos"].find_one({"id": doctor_id}) is not None
            or database["medicos"].find_one({"demoCode": code}) is not None
        ):
            raise RuntimeError(
                "Conflito de identidade demonstrativa; nenhum registro foi alterado."
            )
        clinic = (
            available_demo_clinics[(slot - 1) % len(available_demo_clinics)]
            if modality == PRESENCIAL
            else None
        )
        doctor = _coverage_doctor(
            source_doctors[(slot - 1) % len(source_doctors)],
            specialty,
            modality,
            clinic,
            slot,
            existing_names,
        )
        doctor.update(
            {
                "id": doctor_id,
                "demoCode": code,
                "demo_code": code,
                "email": f"{doctor_id}@demo.callmed.test",
                "crm": f"DEMO-REG-{code.rsplit('-', 1)[-1]}-{slot:03d}",
            }
        )
        if doctor.get("usuarioId") is not None or doctor.get("userId") is not None:
            raise RuntimeError("Perfil demonstrativo não pode criar conta de acesso.")
        if doctor_modalities(doctor) != [modality]:
            raise RuntimeError("O perfil planejado não possui modalidade exclusiva.")
        name_key = _fold(_record_name(doctor))
        if name_key in existing_names:
            raise RuntimeError("A seed gerou nomes demonstrativos duplicados.")
        existing_names.add(name_key)
        new_doctors.append(doctor)
        new_availability.extend(
            _coverage_availabilities(doctor, slot, reference_date)
        )
        slot += 1

    collections_and_records = (
        ("clinicas", clinics),
        ("medicos", new_doctors),
        ("disponibilidades", new_availability),
    )
    for collection_name, records in collections_and_records:
        collection = database[collection_name]
        for record in records:
            _preflight_record(collection, record)
            if (
                collection.find_one({"demoCode": record["demoCode"]}) is not None
                or collection.find_one({"id": record["id"]}) is not None
            ):
                raise RuntimeError(
                    "Conflito com registro existente; seed somente aditiva cancelada."
                )

    after = _specialty_coverage(
        [*existing_doctors, *new_doctors],
        specialties,
        [*availability, *new_availability],
        [*existing_clinics, *clinics],
        appointments,
        reference_date,
    )
    if not after["cobertura_completa"]:
        raise RuntimeError(
            "O plano não completa os dois perfis exclusivos e disponíveis "
            "em todas as especialidades ativas."
        )
    if len(new_doctors) != before["slots_exclusivos_faltantes"]:
        raise RuntimeError("A quantidade planejada diverge dos slots faltantes.")

    inserts = {
        name: len(records)
        for name, records in collections_and_records
    }
    return {
        "database": database.name,
        "counts_before": {
            "doctors_total": len(existing_doctors),
            "doctors_active": sum(_is_active(item) for item in existing_doctors),
            "demo_doctors_active": len(demo_doctors),
            "demo_doctors_eligible": before["profissionais_elegiveis"],
            "clinics_total": len(existing_clinics),
            "demo_clinics_active": len(demo_clinics),
            "specialties_total": database["especialidades"].count_documents({}),
            "specialties_active": len(specialties),
            "availability_total": database["disponibilidades"].count_documents({}),
            "demo_doctors_complete_core": sum(
                bool(
                    _record_name(item)
                    and (item.get("especialidade") or item.get("especialidades"))
                    and (item.get("descricao") or item.get("biografia"))
                    and (item.get("modalidades") or item.get("modalidade"))
                    and item.get("cidade")
                    and item.get("estado")
                    and (item.get("agenda") or item.get("disponibilidades"))
                )
                for item in demo_doctors
            ),
            "duplicate_doctor_ids": len(existing_doctors)
            - len({_record_id(item) for item in existing_doctors}),
            "duplicate_demo_doctor_names": len(demo_doctors)
            - len({_fold(_record_name(item)) for item in demo_doctors}),
            "demo_doctor_fields_present": {},
            "demo_doctor_user_links": {"linked": 0, "valid": 0, "broken": 0},
            "demo_doctors_marked_crm_validated": sum(
                item.get("crmValidado") is True
                or _fold(item.get("validacaoCrm")) == "validado"
                for item in demo_doctors
            ),
        },
        "target": {
            "demo_doctors": 2 * len(specialties),
            "minimum_exclusive_profiles": 2 * len(specialties),
            "demo_clinics": TARGET_CLINICS,
            "specialties_reused": len(specialties),
            "specialties_used_by_new_doctors": len(
                {item["especialidade"] for item in new_doctors}
            ),
        },
        "coverage_before": before,
        "coverage_after": after,
        "specialty_assignments": {
            "missing_exclusive_slots": [
                {
                    "especialidade": item["especialidade"],
                    "presencial": max(0, 1 - item["presencial_exclusivo"]),
                    "online": max(0, 1 - item["online_exclusivo"]),
                }
                for item in before["matriz"]
                if item["presencial_exclusivo"] == 0
                or item["online_exclusivo"] == 0
            ]
        },
        "planned": {
            "medicos": new_doctors,
            "clinicas": clinics,
            "disponibilidades": new_availability,
            "legacy_updates": [],
            "catalog_updates": [],
            "legacy_availabilities": [],
            "inserts": inserts,
        },
    }


def apply_plan(database, plan: dict[str, Any]) -> dict[str, int]:
    if plan["planned"]["legacy_updates"] or plan["planned"]["catalog_updates"]:
        raise RuntimeError("A seed estrita não modifica perfis existentes.")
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
            if (
                collection.find_one({"demoCode": record["demoCode"]}) is not None
                or collection.find_one({"id": record["id"]}) is not None
            ):
                raise RuntimeError(
                    "Registro surgiu após o plano; substituição não permitida."
                )
    for collection_name in ("clinicas", "medicos", "disponibilidades"):
        collection = database[collection_name]
        for record in plan["planned"][collection_name]:
            document = {key: value for key, value in record.items() if key != "_id"}
            collection.insert_one(document)
            inserted_or_updated[f"{collection_name}_inserted"] += 1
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
