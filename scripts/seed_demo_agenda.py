"""Seed idempotente de dados fictícios em MongoDB de teste/homologação.

Nunca execute em produção. O script bloqueia ambientes de produção, exige
``ALLOW_DEMO_DATA=true`` e uma ``MONGO_URI`` explícita de teste. Somente
documentos marcados como demonstração são criados, atualizados ou removidos.
"""

import argparse
import os
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from repositories.database_module import load_database_module
from services.demo_fixtures import (
    DEMO_COLLECTIONS,
    DEMO_PASSWORD,
    DEMO_SCOPE,
    SEED_VERSION,
    build_demo_fixtures,
)

TRUTHY = {"true", "1", "yes"}
UNSAFE_DB_NAMES = {"callmed", "production", "prod"}
UNSAFE_URI_MARKERS = ("callmed", "production", "prod")


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().casefold() in TRUTHY


def is_production():
    environment = (
        os.getenv("ENVIRONMENT")
        or os.getenv("ENV")
        or os.getenv("RAILWAY_ENVIRONMENT")
        or ""
    ).strip().casefold()
    if environment in {"production", "prod", "railway-production"}:
        return True
    return _flag("RENDER") or bool(os.getenv("RENDER_SERVICE_ID"))


def mongo_uri_is_production():
    try:
        host = (urlsplit(os.getenv("MONGO_URI", "")).hostname or "").casefold()
    except ValueError:
        return False
    return any(marker in host for marker in UNSAFE_URI_MARKERS)


def require_demo_environment():
    if is_production():
        raise RuntimeError("Seed fictício bloqueado em produção.")
    if not _flag("ALLOW_DEMO_DATA"):
        raise RuntimeError(
            "Defina ALLOW_DEMO_DATA=true somente em ambiente de teste ou homologação."
        )
    if not os.getenv("MONGO_URI"):
        raise RuntimeError(
            "MONGO_URI de teste/homologação é obrigatório para executar o seed."
        )
    if mongo_uri_is_production() and not _flag("ALLOW_DEMO_DB_NAME_OVERRIDE"):
        raise RuntimeError(
            "MONGO_URI parece apontar para um cluster de produção. Use uma "
            "instância isolada de teste ou defina ALLOW_DEMO_DB_NAME_OVERRIDE=true "
            "apenas em CI descartável."
        )

    db_name = (os.getenv("DB_NAME") or "callmed_test").strip().casefold()
    unsafe_name = db_name in UNSAFE_DB_NAMES or "prod" in db_name
    if unsafe_name and not _flag("ALLOW_DEMO_DB_NAME_OVERRIDE"):
        raise RuntimeError(
            "DB_NAME parece ser de produção. Use um banco isolado de teste ou "
            "defina ALLOW_DEMO_DB_NAME_OVERRIDE=true apenas em CI descartável."
        )


def clean_demo(database):
    removed = {}
    demo_filter = {
        "$or": [
            {"dataOrigin": "demo"},
            {"isDemo": True},
            {"demoCode": {"$regex": "^DEMO-"}},
        ]
    }
    for name in DEMO_COLLECTIONS:
        collection = getattr(database, name, None)
        if collection is None:
            continue
        removed[name] = collection.delete_many(demo_filter).deleted_count
    return removed


def upsert_demo(collection, demo_code, document):
    existing = collection.find_one({"demoCode": demo_code})
    if document.get("id") is not None:
        conflicting = collection.find_one(
            {
                "id": document["id"],
                "$or": [
                    {"dataOrigin": {"$ne": "demo"}},
                    {"dataOrigin": {"$exists": False}},
                ],
            }
        )
        if conflicting is not None:
            raise RuntimeError(
                f"ID {document['id']} já pertence a registro não fictício; "
                "o seed não pode sobrescrever dados reais."
            )

    # ``isDemo`` não é aplicado de propósito: os profissionais e agendamentos
    # fictícios precisam participar das regras normais de busca e agendamento.
    # A identificação de demonstração usa apenas metadados (demoCode,
    # dataOrigin, demoScope, seedVersion), que não alteram o negócio.
    marked = {
        **document,
        "dataOrigin": "demo",
        "demoCode": demo_code,
        "demoScope": DEMO_SCOPE,
        "seedVersion": SEED_VERSION,
    }
    if existing:
        collection.replace_one({"_id": existing["_id"]}, marked)
        return existing.get("id")
    result = collection.insert_one(marked)
    return marked.get("id") or str(result.inserted_id)


def planned_counts(today=None):
    fixtures = build_demo_fixtures(today)
    return {name: len(records) for name, records in fixtures.items()}


def seed(database, today=None, dry_run=False):
    counts = {name: 0 for name in DEMO_COLLECTIONS}
    fixtures = build_demo_fixtures(today)

    for collection_name, records in fixtures.items():
        collection = getattr(database, collection_name, None)
        if collection is None:
            raise RuntimeError(f"Coleção de destino não existe: {collection_name}")
        for record in records:
            document = {
                key: value
                for key, value in record.items()
                if key not in {"isDemo", "dataOrigin", "demoCode", "demoScope"}
            }
            if not dry_run:
                upsert_demo(collection, record["demoCode"], document)
            counts[collection_name] += 1

    return counts


def verify_demo(database):
    """Confere integridade referencial mínima dos registros fictícios atuais."""
    pattern = re.compile(r"^DEMO-")
    for name in DEMO_COLLECTIONS:
        collection = getattr(database, name, None)
        if collection is None:
            continue
        for item in collection.find({"demoCode": pattern}):
            if item.get("seedVersion") != SEED_VERSION:
                raise RuntimeError(
                    f"{name}/{item.get('demoCode')} com seedVersion inesperado."
                )

    patient_ids = {
        item.get("id")
        for item in database.pacientes.find({"demoCode": pattern})
        if item.get("id") is not None
    }
    doctor_ids = {
        item.get("id")
        for item in database.medicos.find({"demoCode": pattern})
        if item.get("id") is not None
    }
    user_ids = {
        item.get("id")
        for item in database.usuarios.find({"demoCode": pattern})
        if item.get("id") is not None
    }
    appointment_ids = {
        item.get("id")
        for item in database.agendamentos.find({"demoCode": pattern})
        if item.get("id") is not None
    }

    for appointment in database.agendamentos.find({"demoCode": pattern}):
        patient_id = appointment.get("pacienteId", appointment.get("paciente_id"))
        doctor_id = appointment.get("medicoId", appointment.get("medico_id"))
        if patient_id not in patient_ids:
            raise RuntimeError(f"Agendamento {appointment.get('id')} sem paciente fictício.")
        if doctor_id not in doctor_ids:
            raise RuntimeError(f"Agendamento {appointment.get('id')} sem médico fictício.")

    for notification in database.notificacoes.find({"demoCode": pattern}):
        if notification.get("usuarioId") not in user_ids:
            raise RuntimeError(
                f"Notificação {notification.get('id')} sem usuário fictício."
            )
        if notification.get("referenciaId") not in appointment_ids:
            raise RuntimeError(
                f"Notificação {notification.get('id')} sem agendamento fictício."
            )

    return {
        "usuarios": len(user_ids),
        "pacientes": len(patient_ids),
        "medicos": len(doctor_ids),
        "agendamentos": len(appointment_ids),
    }


def list_accounts():
    fixtures = build_demo_fixtures(date.today())
    print(f"Senha comum de demonstração: {DEMO_PASSWORD}")
    for record in fixtures["usuarios"]:
        role = "Administrador" if record["tipo"] == "admin" else (
            "Paciente" if record["tipo"] == "paciente" else "Médico"
        )
        print(f"{role:14} {record['email']:34} demoCode={record['demoCode']}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clean", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--list-accounts", action="store_true")
    args = parser.parse_args()

    if args.list_accounts:
        list_accounts()
        return

    if not args.dry_run:
        require_demo_environment()

    db_name = (os.getenv("DB_NAME") or "callmed_test").strip()
    print(f"Ambiente de seed: {db_name} (escopo {DEMO_SCOPE})")

    if args.dry_run:
        print("Plano (nenhuma escrita realizada):")
        for name, count in planned_counts().items():
            print(f"  {name}: {count}")
        return

    module = load_database_module(
        mongo_uri=os.getenv("MONGO_URI"),
        db_name=db_name,
    )
    database = module.db

    if args.verify:
        verified = verify_demo(database)
        print("Integridade referencial verificada (nenhuma escrita realizada):")
        for name, count in verified.items():
            print(f"  {name}: {count}")
        return

    if args.clean:
        removed = clean_demo(database)
        print("Registros fictícios removidos:")
        for name, count in removed.items():
            print(f"  {name}: {count}")
        return

    counts = seed(database)
    print("Registros fictícios criados ou atualizados:")
    for name, count in counts.items():
        print(f"  {name}: {count}")


if __name__ == "__main__":
    main()
