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
from services.modality import ONLINE, PRESENCIAL, normalize_modalities  # noqa: E402

DEMO_SCOPE = "callmed-professional-catalog-v1"
TARGET_DOCTORS = 30
TARGET_CLINICS = 6
SPECIALTIES = (
    "Clínica Médica",
    "Cardiologia",
    "Dermatologia",
    "Pediatria",
    "Ortopedia e Traumatologia",
    "Ginecologia e Obstetrícia",
    "Neurologia",
    "Psiquiatria",
    "Endocrinologia e Metabologia",
    "Oftalmologia",
    "Otorrinolaringologia",
    "Gastroenterologia",
)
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


def _record_id(record: dict[str, Any]) -> Any:
    return record.get("id", record.get("_id"))


def _specialty_index(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_name: dict[str, dict[str, Any]] = {}
    for record in records:
        name = _record_name(record)
        if name:
            by_name.setdefault(_fold(name), record)
    aliases = {
        "Clínica Médica": ("Clínica Médica", "Clínica Geral"),
        "Cardiologia": ("Cardiologia",),
        "Dermatologia": ("Dermatologia",),
        "Pediatria": ("Pediatria",),
        "Ortopedia e Traumatologia": ("Ortopedia e Traumatologia", "Ortopedia"),
        "Ginecologia e Obstetrícia": (
            "Ginecologia e Obstetrícia",
            "Ginecologia",
        ),
        "Neurologia": ("Neurologia",),
        "Psiquiatria": ("Psiquiatria",),
        "Endocrinologia e Metabologia": (
            "Endocrinologia e Metabologia",
            "Endocrinologia",
        ),
        "Oftalmologia": ("Oftalmologia",),
        "Otorrinolaringologia": ("Otorrinolaringologia",),
        "Gastroenterologia": ("Gastroenterologia",),
    }
    resolved: dict[str, dict[str, Any]] = {}
    missing = []
    for requested in SPECIALTIES:
        match = next(
            (by_name[_fold(alias)] for alias in aliases[requested] if _fold(alias) in by_name),
            None,
        )
        if match is None:
            missing.append(requested)
        else:
            resolved[requested] = match
    if missing:
        raise RuntimeError(
            "Especialidades necessárias não encontradas no catálogo existente: "
            + ", ".join(missing)
        )
    return resolved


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
    specialty_names: list[str],
    specialty_records: dict[str, dict[str, Any]],
    clinic_ids: list[str],
    existing_names: set[str],
) -> dict[str, Any]:
    primary = specialty_names[(slot - 1) % len(specialty_names)]
    additional = specialty_names[(slot) % len(specialty_names)]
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
            "especialidades": [primary, additional],
            "especialidadesAdicionais": [additional],
            "especialidadeIds": [
                _record_id(specialty_records[primary]),
                _record_id(specialty_records[additional]),
            ],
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
    specialty_records: list[dict[str, Any]],
    today: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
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
    candidates.sort(key=lambda item: str(_record_id(item)))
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

    specialty_by_name = {
        _fold(_record_name(item)): item
        for item in specialty_records
        if _record_name(item)
    }
    clinic_by_id = {
        str(_record_id(item)): item for item in clinic_records if _record_id(item) is not None
    }
    profile_updates = []
    availability_records = []
    specialty_mapping = _specialty_index(specialty_records)
    cities = ("Recife", "Olinda", "Paulista", "Jaboatão dos Guararapes", "Camaragibe", "São Lourenço da Mata")

    for index, doctor in enumerate(candidates):
        identifier = _record_id(doctor)
        slot = index + 1
        specialty = doctor.get("especialidade")
        if not isinstance(specialty, str):
            specialties = doctor.get("especialidades")
            specialty = specialties[0] if isinstance(specialties, list) and specialties else ""
        specialty_record = specialty_by_name.get(_fold(specialty))
        if not specialty_record:
            specialty_record = specialty_mapping.get(specialty)
        canonical_specialty = _record_name(specialty_record) if specialty_record else str(specialty or "Clínica Médica")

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
        if _missing(doctor.get("especialidades")) and specialty:
            updates["especialidades"] = [str(specialty)]
        if _missing(doctor.get("especialidadeIds")) and specialty_record:
            updates["especialidadeIds"] = [_record_id(specialty_record)]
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
                {"_id": doctor.get("_id"), "id": identifier, "fields": updates}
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
    specialty_records = _specialty_index(existing_specialties)
    specialty_names = list(SPECIALTIES)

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
        existing_specialties,
        today or date.today(),
    )
    all_names = {_fold(_record_name(record)) for record in existing_doctors if _record_name(record)}
    doctors = []
    for slot in range(len(active_demo_doctors) + 1, len(active_demo_doctors) + doctors_to_add + 1):
        source_record = source["medicos"][slot - 1]
        doctor = _source_doctor(
            source_record,
            slot,
            specialty_names,
            specialty_records,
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

    projected_doctors = []
    updates_by_object_id = {
        str(item["_id"]): item["fields"] for item in legacy_updates
    }
    for existing in existing_doctors:
        projected = dict(existing)
        projected.update(updates_by_object_id.get(str(existing.get("_id")), {}))
        projected_doctors.append(projected)
    projected_doctors.extend(doctors)
    projected_demo = _eligible_demo_doctors(projected_doctors)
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
            "demo_doctors_eligible": len(active_demo_doctors),
            "clinics_total": len(existing_clinics),
            "demo_clinics_active": len(existing_demo_clinics),
            "specialties_total": len(existing_specialties),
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
            "specialties_reused": len(specialty_records),
            "specialties_used_by_new_doctors": len(
                {item.get("especialidade") for item in doctors}
            ),
        },
        "planned": {
            "medicos": doctors,
            "clinicas": clinics,
            "disponibilidades": availabilities,
            "legacy_updates": legacy_updates,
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
            "legacy_profile_codes": [
                item["fields"]["demoCode"]
                for item in planned["legacy_updates"]
                if item["fields"].get("demoCode")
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
        },
        "after_expected": {
            "eligible_demo_doctors": before["demo_doctors_eligible"] + planned["inserts"]["medicos"],
            "active_demo_clinics": before["demo_clinics_active"] + planned["inserts"]["clinicas"],
            "specialties_total": before["specialties_total"],
            "availability_total": before["availability_total"] + planned["inserts"]["disponibilidades"],
        },
        "writes": writes,
    }
    return result


def _duplicate_seed_codes(collection) -> int:
    count = collection.count_documents({"demoScope": DEMO_SCOPE})
    codes = collection.distinct("demoCode", {"demoScope": DEMO_SCOPE})
    return count - len(codes)


def main(argv: list[str] | None = None) -> int:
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
            verified = build_plan(database)
            output["after_verified"] = {
                "doctors_total": verified["counts_before"]["doctors_total"],
                "doctors_active": verified["counts_before"]["doctors_active"],
                "eligible_demo_doctors": verified["counts_before"]["demo_doctors_eligible"],
                "clinics_total": verified["counts_before"]["clinics_total"],
                "active_demo_clinics": verified["counts_before"]["demo_clinics_active"],
                "specialties_total": verified["counts_before"]["specialties_total"],
                "availability_total": verified["counts_before"]["availability_total"],
                "seed_owned_demo_doctors": database["medicos"].count_documents(
                    {"demoScope": DEMO_SCOPE}
                ),
                "duplicate_seed_codes": {
                    name: _duplicate_seed_codes(database[name])
                    for name in COLLECTIONS
                },
                "legacy_profiles_enriched": writes["legacy_profiles"],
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
