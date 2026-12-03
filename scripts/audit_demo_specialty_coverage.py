"""Read-only coverage audit for active matchmaking specialties and demo doctors."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pymongo import MongoClient  # noqa: E402

from config.config import load_config  # noqa: E402
from scripts.seed_demo_professionals import (  # noqa: E402
    _eligible_demo_doctors,
    _record_id,
    _record_name,
)
from services.matchmaking_service import (  # noqa: E402
    MatchmakingService,
    _normalize_match_text,
)
from services.modality import ONLINE, PRESENCIAL, doctor_modalities  # noqa: E402


def _specialty_name(record: dict[str, Any]) -> str:
    value = record.get("nome") or record.get("name") or record.get("especialidade")
    return value.strip() if isinstance(value, str) else ""


def _demo_group(doctor: dict[str, Any]) -> str:
    code = str(doctor.get("demoCode") or doctor.get("demo_code") or "").upper()
    if code.startswith("DEMO-CATALOG-LEGACY-MED-"):
        return "legado"
    if code.startswith("DEMO-CATALOG-MED-"):
        return "seed_catalogo"
    return "outros"


def _unmapped_references(
    doctor: dict[str, Any],
    by_name: dict[str, dict[str, Any]],
    by_id: dict[str, dict[str, Any]],
) -> list[str]:
    references = []
    for field in ("especialidade", "especialidades", "especialidadeIds", "specialties"):
        value = doctor.get(field)
        if isinstance(value, list):
            references.extend(value)
        elif value:
            references.append(value)

    unmapped = []
    for reference in references:
        if isinstance(reference, dict):
            identifier = reference.get("id") or reference.get("_id")
            label = (
                reference.get("nome")
                or reference.get("name")
                or reference.get("especialidade")
            )
        else:
            identifier = reference if str(reference) in by_id else None
            label = reference if isinstance(reference, str) and identifier is None else None
        record = by_id.get(str(identifier)) if identifier is not None else None
        if record is None and label:
            record = by_name.get(_normalize_match_text(label))
        if record is None and isinstance(label, str):
            value = label.strip()
            if (
                value
                and len(value) <= 80
                and "@" not in value
                and not re.search(r"\d{4,}", value)
            ):
                unmapped.append(value)
    return unmapped


def build_coverage_report(
    specialty_records: list[dict[str, Any]],
    doctor_records: list[dict[str, Any]],
    database_name: str,
) -> dict[str, Any]:
    active_specialties = [
        item
        for item in specialty_records
        if str(item.get("status", "ativo")).strip().casefold() == "ativo"
        and _specialty_name(item)
    ]
    active_specialty_names = {
        _normalize_match_text(_specialty_name(item))
        for item in active_specialties
    }
    active_by_name: dict[str, dict[str, Any]] = {}
    active_by_id: dict[str, dict[str, Any]] = {}
    for item in active_specialties:
        name_key = _normalize_match_text(_specialty_name(item))
        active_by_name.setdefault(name_key, item)
        if _record_id(item) is not None:
            active_by_id[str(_record_id(item))] = item

    service = object.__new__(MatchmakingService)
    demo_doctors = [
        doctor
        for doctor in _eligible_demo_doctors(doctor_records)
        if str(doctor.get("status", "ativo")).strip().casefold() == "ativo"
        and _record_name(doctor)
        and _record_id(doctor) is not None
    ]

    rows_by_name: dict[str, dict[str, Any]] = {}
    for specialty in active_specialties:
        name = _specialty_name(specialty)
        key = _normalize_match_text(name)
        rows_by_name.setdefault(
            key,
            {
                "id": str(_record_id(specialty))
                if _record_id(specialty) is not None
                else None,
                "especialidade": name,
                "validos": 0,
                "presencial": 0,
                "online": 0,
                "ambas": 0,
                "legado": 0,
                "seed_catalogo": 0,
                "outros": 0,
                "legado_presencial": 0,
                "legado_online": 0,
                "legado_ambas": 0,
                "seed_catalogo_presencial": 0,
                "seed_catalogo_online": 0,
                "seed_catalogo_ambas": 0,
            },
        )

    eligible_doctor_count = 0
    doctors_without_active_specialty = 0
    doctors_without_persisted_modality = 0
    unmapped_reference_count = 0
    demo_groups = {
        group: {
            "total": 0,
            "sem_especialidade_ativa": 0,
            "elegiveis": 0,
            "presencial_apenas": 0,
            "online_apenas": 0,
            "ambas": 0,
            "sem_modalidade_persistida": 0,
        }
        for group in ("legado", "seed_catalogo", "outros")
    }
    for doctor in demo_doctors:
        group = _demo_group(doctor)
        demo_groups[group]["total"] += 1
        modalities = doctor_modalities(doctor)
        if not doctor.get("modalidades") and not doctor.get("modalidade"):
            doctors_without_persisted_modality += 1
            demo_groups[group]["sem_modalidade_persistida"] += 1
        elif modalities == [PRESENCIAL]:
            demo_groups[group]["presencial_apenas"] += 1
        elif modalities == [ONLINE]:
            demo_groups[group]["online_apenas"] += 1
        elif PRESENCIAL in modalities and ONLINE in modalities:
            demo_groups[group]["ambas"] += 1
        resolved = MatchmakingService._doctor_specialties(
            service, doctor, active_by_name, active_by_id
        )
        resolved_keys = {
            _normalize_match_text(name)
            for name in resolved
            if _normalize_match_text(name) in active_specialty_names
        }
        if not resolved_keys:
            doctors_without_active_specialty += 1
            demo_groups[group]["sem_especialidade_ativa"] += 1
            unmapped_reference_count += len(
                _unmapped_references(doctor, active_by_name, active_by_id)
            )
            continue

        eligible_doctor_count += 1
        demo_groups[group]["elegiveis"] += 1
        for key in resolved_keys:
            row = rows_by_name[key]
            row["validos"] += 1
            if PRESENCIAL in modalities:
                row["presencial"] += 1
            if ONLINE in modalities:
                row["online"] += 1
            if PRESENCIAL in modalities and ONLINE in modalities:
                row["ambas"] += 1
            row[group] += 1
            if group in {"legado", "seed_catalogo"}:
                if PRESENCIAL in modalities:
                    row[f"{group}_presencial"] += 1
                if ONLINE in modalities:
                    row[f"{group}_online"] += 1
                if PRESENCIAL in modalities and ONLINE in modalities:
                    row[f"{group}_ambas"] += 1

    rows = sorted(
        rows_by_name.values(),
        key=lambda item: (item["especialidade"].casefold(), str(item["id"])),
    )
    uncovered = [
        item["especialidade"] for item in rows if item["validos"] == 0
    ]
    missing_in_person = [
        item["especialidade"] for item in rows if item["presencial"] == 0
    ]
    missing_online = [item["especialidade"] for item in rows if item["online"] == 0]
    needs_second = [
        item["especialidade"] for item in rows if item["validos"] < 2
    ]

    return {
        "database": database_name,
        "especialidades_ativas": len(active_specialties),
        "especialidades_com_profissionais": len(rows) - len(uncovered),
        "especialidades_com_presencial": len(rows) - len(missing_in_person),
        "especialidades_com_online": len(rows) - len(missing_online),
        "especialidades_com_ambas_modalidades": sum(
            item["presencial"] > 0 and item["online"] > 0 for item in rows
        ),
        "profissionais_demo_elegiveis": eligible_doctor_count,
        "profissionais_demo_sem_especialidade_ativa": doctors_without_active_specialty,
        "profissionais_sem_modalidade_persistida": doctors_without_persisted_modality,
        "profissionais_demo_por_origem": demo_groups,
        "referencias_especialidade_nao_mapeadas": unmapped_reference_count,
        "sem_profissionais": uncovered,
        "sem_presencial": missing_in_person,
        "sem_online": missing_online,
        "precisam_segundo_profissional": needs_second,
        "matriz": rows,
        "cobertura_completa": not uncovered,
    }


def run() -> tuple[dict[str, Any], int]:
    config = load_config()
    database_name = str(config.get("DB_NAME") or "callmed").strip() or "callmed"
    uri = str(config.get("MONGO_URI") or "").strip()
    if not uri:
        raise RuntimeError("MONGO_URI ausente; nenhuma consulta foi realizada.")

    client = MongoClient(
        uri,
        serverSelectionTimeoutMS=5000,
        connectTimeoutMS=5000,
        appname="callmed-demo-specialty-coverage-audit",
    )
    try:
        client.admin.command("ping")
        database = client[database_name]
        specialties = list(
            database["especialidades"].find(
                {},
                {
                    "_id": 1,
                    "id": 1,
                    "nome": 1,
                    "name": 1,
                    "especialidade": 1,
                    "status": 1,
                },
            )
        )
        doctors = list(
            database["medicos"].find(
                {},
                {
                    "_id": 1,
                    "id": 1,
                    "nome": 1,
                    "name": 1,
                    "status": 1,
                    "isDemo": 1,
                    "is_demo": 1,
                    "demo": 1,
                    "perfilDemonstrativo": 1,
                    "origem": 1,
                    "dataOrigin": 1,
                    "demoCode": 1,
                    "demo_code": 1,
                    "crm": 1,
                    "email": 1,
                    "especialidade": 1,
                    "especialidades": 1,
                    "especialidadeIds": 1,
                    "specialties": 1,
                    "modalidades": 1,
                    "modalidade": 1,
                },
            )
        )
        report = build_coverage_report(specialties, doctors, database_name)
        return report, 0 if report["cobertura_completa"] else 1
    finally:
        client.close()


def main(argv: list[str] | None = None) -> int:
    reconfigure_stdout = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure_stdout):
        reconfigure_stdout(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description="Audita cobertura de especialidades sem modificar o MongoDB."
    )
    parser.add_argument("--json", action="store_true", help="Emite relatório JSON.")
    args = parser.parse_args(argv)
    report, exit_code = run()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"Banco: {report['database']} | especialidades ativas: "
            f"{report['especialidades_ativas']} | profissionais elegíveis: "
            f"{report['profissionais_demo_elegiveis']}"
        )
        print("Especialidade | Presencial | Online | Ambas | Total")
        for item in report["matriz"]:
            print(
                f"{item['especialidade']} | {item['presencial']} | "
                f"{item['online']} | {item['ambas']} | {item['validos']}"
            )
        if report["sem_profissionais"]:
            print("Sem profissionais: " + ", ".join(report["sem_profissionais"]))
        if report["precisam_segundo_profissional"]:
            print(
                "Precisam de segundo profissional: "
                + ", ".join(report["precisam_segundo_profissional"])
            )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
