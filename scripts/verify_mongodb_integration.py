"""Diagnóstico SOMENTE LEITURA da integração CallMed + MongoDB.

Objetivo
--------
Permitir que a pessoa responsável pelo banco valide a conexão e o esquema sem
executar seed, sem criar índices, sem escrever documentos e sem expor
credenciais ou dados pessoais.

O script usa a configuração oficial do backend (``config/config.py``) e os
nomes de coleções oficiais (``repositories/database_module.py``). Ele NÃO
instancia ``MongoRepository`` porque o construtor dessa classe cria índices.

Estados de saída
----------------
0  OK (conexão, coleções e amostra de esquema válidos)
2  MONGO_URI ausente
3  falha de autenticação/autorização
4  banco inalcançável (DNS/rede) ou timeout de seleção de servidor
5  coleção obrigatória ausente
6  amostra de esquema incompatível
1  erro desconhecido

Uso
---
    python scripts/verify_mongodb_integration.py
    python scripts/verify_mongodb_integration.py --json
    python scripts/verify_mongodb_integration.py --timeout-ms 4000 --json

Privacidade
-----------
Nenhum valor de documento, e-mail, nome, telefone, CRM ou URI é impresso.
Somente nomes de coleções, contagens, nomes de campos esperados e o estado da
conexão são relatados.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pymongo import MongoClient  # noqa: E402
from pymongo.errors import (  # noqa: E402
    ConfigurationError,
    InvalidURI,
    OperationFailure,
    PyMongoError,
    ServerSelectionTimeoutError,
)

from config.config import load_config  # noqa: E402
from repositories.database_module import COLLECTION_NAMES  # noqa: E402

EXIT_OK = 0
EXIT_UNKNOWN = 1
EXIT_MISSING_URI = 2
EXIT_AUTH = 3
EXIT_UNREACHABLE = 4
EXIT_MISSING_COLLECTION = 5
EXIT_SCHEMA = 6

REQUIRED_COLLECTIONS = tuple(dict.fromkeys((*COLLECTION_NAMES, "disponibilidades")))

# Grupos de campos: pelo menos um campo de cada grupo deve existir na amostra.
# A checagem é deliberadamente tolerante porque o MongoDB não possui esquema
# rígido e o CallMed aceita aliases camelCase/snake_case em registros legados.
EXPECTED_FIELD_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    "usuarios": (("id",), ("email", "nome")),
    "pacientes": (("id",), ("nome", "usuarioId", "usuario_id")),
    "medicos": (("id",), ("nome",), ("especialidade", "especialidades")),
    "clinicas": (("id",), ("nome",)),
    "especialidades": (
        ("id", "_id"),
        ("nome", "name", "especialidade", "especialidadeNome"),
    ),
    "agendamentos": (
        ("id",),
        ("pacienteId", "paciente_id"),
        ("medicoId", "medico_id"),
        ("data",),
    ),
    "configuracoes_usuario": (("usuarioId", "usuario_id"), ("tipo",)),
    "triagens": (("id",), ("pacienteId", "paciente_id")),
    "notificacoes": (("id",), ("usuarioId", "usuario_id")),
    "disponibilidades": (
        ("id",),
        ("medicoId", "medico_id"),
        ("data", "diaSemana", "dia_semana"),
    ),
}

REQUIRED_APPOINTMENT_INDEXES = {
    "uniq_active_appointment_slot",
    "uniq_active_appointment_time_segments",
    "uniq_appointment_request_id",
    "appointment_calendar_doctor_date",
    "appointment_calendar_patient_date",
    "appointment_calendar_clinic_status",
}

DEMO_QUERY = {
    "$or": [
        {"demoCode": {"$regex": "^DEMO-"}},
        {"isDemo": True},
        {"is_demo": True},
        {"origem": "demo"},
        {"dataOrigin": "demo"},
    ]
}


def _classify_exception(error: BaseException) -> tuple[str, int]:
    """Classifica sem imprimir a mensagem bruta (que pode conter host/URI)."""
    text = str(error).casefold()
    if isinstance(error, (ConfigurationError, InvalidURI)):
        return "URI de conexão inválida", EXIT_UNKNOWN
    if isinstance(error, OperationFailure):
        if getattr(error, "code", None) in {13, 18} or "auth" in text:
            return "Falha de autenticação/autorização", EXIT_AUTH
        return "Falha operacional no MongoDB", EXIT_UNKNOWN
    if isinstance(error, ServerSelectionTimeoutError):
        dns_markers = (
            "getaddrinfo",
            "name or service",
            "nodename nor servname",
            "unknown host",
            "dns",
        )
        if any(marker in text for marker in dns_markers):
            return "Banco inalcançável (DNS/rede)", EXIT_UNREACHABLE
        return "Timeout ao selecionar servidor MongoDB", EXIT_UNREACHABLE
    if isinstance(error, PyMongoError):
        return "Erro do driver MongoDB", EXIT_UNKNOWN
    return "Erro desconhecido", EXIT_UNKNOWN


def _document_matches_groups(document: dict[str, Any], groups: tuple[tuple[str, ...], ...]) -> bool:
    return all(any(field in document for field in group) for group in groups)


def _sample_schema(collection, collection_name: str, sample_size: int = 25) -> dict[str, Any]:
    if collection_name not in EXPECTED_FIELD_GROUPS:
        return {"ok": True, "amostra": 0, "problema": None}
    projection = {
        field: 1
        for group in EXPECTED_FIELD_GROUPS[collection_name]
        for field in group
    }
    documents = list(collection.find({}, projection).limit(sample_size))
    if not documents:
        return {"ok": True, "amostra": 0, "problema": None}
    matches = sum(
        1
        for document in documents
        if _document_matches_groups(document, EXPECTED_FIELD_GROUPS[collection_name])
    )
    if matches == 0:
        flat = [field for group in EXPECTED_FIELD_GROUPS[collection_name] for field in group]
        return {
            "ok": False,
            "amostra": len(documents),
            "problema": (
                f"{collection_name}: nenhum dos {len(documents)} documentos "
                f"amostrados contém os campos esperados ({', '.join(flat)})."
            ),
        }
    return {"ok": True, "amostra": len(documents), "problema": None}


def _demo_relationships(database, timeout_ms: int) -> dict[str, int]:
    """Conta vínculos demonstrativos quebrados sem expor IDs ou nomes."""
    demo_filter = {
        "$or": [
            {"isDemo": True},
            {"is_demo": True},
            {"origem": "demo"},
            {"dataOrigin": "demo"},
        ]
    }
    patient_ids = {str(value) for value in database["pacientes"].distinct("id")}
    doctor_ids = {str(value) for value in database["medicos"].distinct("id")}
    clinic_ids = {str(value) for value in database["clinicas"].distinct("id")}
    user_ids = {str(value) for value in database["usuarios"].distinct("id")}
    recipient_ids = patient_ids | user_ids

    appointments = list(
        database["agendamentos"].find(
            demo_filter,
            {
                "pacienteId": 1,
                "paciente_id": 1,
                "medicoId": 1,
                "medico_id": 1,
                "clinicaId": 1,
                "clinica_id": 1,
            },
            max_time_ms=timeout_ms,
        ).limit(10000)
    )
    notifications = list(
        database["notificacoes"].find(
            demo_filter,
            {"usuarioId": 1, "usuario_id": 1},
            max_time_ms=timeout_ms,
        ).limit(10000)
    )

    def _value(document: dict[str, Any], *keys: str) -> str:
        for key in keys:
            if document.get(key) is not None:
                return str(document[key])
        return ""

    return {
        "agendamentos_demo": len(appointments),
        "agendamentos_sem_paciente": sum(
            1 for item in appointments if _value(item, "pacienteId", "paciente_id") not in patient_ids
        ),
        "agendamentos_sem_medico": sum(
            1 for item in appointments if _value(item, "medicoId", "medico_id") not in doctor_ids
        ),
        "agendamentos_sem_clinica": sum(
            1
            for item in appointments
            if _value(item, "clinicaId", "clinica_id")
            and _value(item, "clinicaId", "clinica_id") not in clinic_ids
        ),
        "notificacoes_demo": len(notifications),
        "notificacoes_sem_destinatario": sum(
            1
            for item in notifications
            if _value(item, "usuarioId", "usuario_id") not in recipient_ids
        ),
    }


def _base_report(database_name: str) -> dict[str, Any]:
    return {
        "status": "ok",
        "categoria": "ok",
        "database": database_name,
        "colecoes_esperadas": list(REQUIRED_COLLECTIONS),
        "colecoes_presentes": [],
        "colecoes_faltantes": [],
        "contagens": {},
        "demonstrativos": {},
        "relacionamentos_demo": {},
        "medicos_ativos": 0,
        "medicos_demo_explicit": 0,
        "medicos_demo_legado": 0,
        "usuarios_medico": 0,
        "usuarios_paciente": 0,
        "perfis_medicos": 0,
        "schema_ok": True,
        "schema_problemas": [],
        "indices_agendamentos_ausentes": [],
        "mensagem": "Conexão e esquema mínimos validados (somente leitura).",
    }


def _error_report(database_name: str, category: str, message: str) -> dict[str, Any]:
    report = _base_report(database_name)
    report.update(
        {
            "status": "erro",
            "categoria": category,
            "mensagem": message,
        }
    )
    return report


def run(timeout_ms: int = 4000) -> tuple[dict[str, Any], int]:
    try:
        config = load_config()
    except Exception as error:  # configuração inválida não deve vazar detalhes
        return _error_report("(não definido)", "configuracao_invalida", type(error).__name__), EXIT_UNKNOWN

    database_name = str(config.get("DB_NAME") or "callmed").strip() or "callmed"
    uri = str(config.get("MONGO_URI") or "").strip()
    if not uri:
        return (
            _error_report(
                database_name,
                "MONGO_URI ausente",
                "Defina MONGO_URI no .env do backend (não a envie por chat/log).",
            ),
            EXIT_MISSING_URI,
        )

    client = MongoClient(
        uri,
        serverSelectionTimeoutMS=timeout_ms,
        connectTimeoutMS=timeout_ms,
        socketTimeoutMS=max(timeout_ms, 1000),
        appname="callmed-mongo-diagnostic-readonly",
    )
    try:
        client.admin.command("ping")
    except Exception as error:
        category, code = _classify_exception(error)
        client.close()
        return _error_report(database_name, category, category), code

    database = client[database_name]
    report = _base_report(database_name)
    try:
        present = set(database.list_collection_names())
        report["colecoes_presentes"] = sorted(present)
        missing = [name for name in REQUIRED_COLLECTIONS if name not in present]
        report["colecoes_faltantes"] = missing

        schema_problems: list[str] = []
        for name in REQUIRED_COLLECTIONS:
            if name not in present:
                continue
            collection = database[name]
            report["contagens"][name] = collection.count_documents(
                {}, maxTimeMS=timeout_ms
            )
            try:
                demo_count = collection.count_documents(DEMO_QUERY, maxTimeMS=timeout_ms)
            except PyMongoError:
                demo_count = 0
            report["demonstrativos"][name] = demo_count
            schema = _sample_schema(collection, name)
            if not schema["ok"] and schema["problema"]:
                schema_problems.append(schema["problema"])

        if "medicos" in present:
            medicos = database["medicos"]
            report["perfis_medicos"] = medicos.count_documents(
                {}, maxTimeMS=timeout_ms
            )
            report["medicos_ativos"] = medicos.count_documents(
                {"status": {"$regex": "^ativo$", "$options": "i"}},
                maxTimeMS=timeout_ms,
            )
            report["medicos_demo_explicit"] = medicos.count_documents(
                DEMO_QUERY,
                maxTimeMS=timeout_ms,
            )
            report["medicos_demo_legado"] = medicos.count_documents(
                {
                    "$or": [
                        {"crm": {"$regex": "^demo-", "$options": "i"}},
                        {
                            "email": {
                                "$regex": "@demo\\.callmed\\.test$",
                                "$options": "i",
                            }
                        },
                    ]
                },
                maxTimeMS=timeout_ms,
            )
        if "usuarios" in present:
            usuarios = database["usuarios"]
            report["usuarios_medico"] = (
                usuarios.count_documents(
                    {"tipo": "medico"}, maxTimeMS=timeout_ms
                )
                + usuarios.count_documents(
                    {"papel": "medico"}, maxTimeMS=timeout_ms
                )
                + usuarios.count_documents(
                    {"tipoClinica": "medico"}, maxTimeMS=timeout_ms
                )
            )
            report["usuarios_paciente"] = (
                usuarios.count_documents(
                    {"tipo": "paciente"}, maxTimeMS=timeout_ms
                )
                + usuarios.count_documents(
                    {"papel": "paciente"}, maxTimeMS=timeout_ms
                )
            )

        report["relacionamentos_demo"] = _demo_relationships(database, timeout_ms)
        indexes = database["agendamentos"].index_information()
        report["indices_agendamentos_ausentes"] = sorted(
            REQUIRED_APPOINTMENT_INDEXES - set(indexes)
        )
        report["schema_problemas"] = schema_problems
        report["schema_ok"] = not schema_problems
        if missing:
            report.update(
                {
                    "status": "aviso",
                    "categoria": "colecao_ausente",
                    "mensagem": (
                        "Conexão válida; coleções ausentes: "
                        + ", ".join(missing)
                        + "; contagens das coleções existentes foram coletadas."
                    ),
                }
            )
            if "disponibilidades" in missing:
                report["mensagem"] = (
                    "Conexão válida; coleções existentes foram contadas. "
                    "A coleção disponibilidades está ausente."
                )
        if schema_problems:
            report.update(
                {
                    "status": "erro",
                    "categoria": "schema_incompativel",
                    "mensagem": "Amostra de esquema incompatível; veja schema_problemas.",
                }
            )
            return report, EXIT_SCHEMA

        if not missing:
            report["mensagem"] = (
                "Conexão, coleções obrigatórias e amostra de esquema válidas "
                "(nenhuma escrita realizada)."
            )
        return report, EXIT_OK
    except Exception as error:
        category, code = _classify_exception(error)
        report.update(
            {
                "status": "erro",
                "categoria": category,
                "mensagem": f"{category} durante a inspeção somente leitura.",
            }
        )
        return report, code
    finally:
        client.close()


def _print_human(report: dict[str, Any], exit_code: int) -> None:
    print("CallMed - diagnóstico MongoDB (somente leitura)")
    print(f"Status: {report['status'].upper()} | categoria: {report['categoria']}")
    print(f"Banco: {report['database']}")
    print(f"Mensagem: {report['mensagem']}")
    if report.get("contagens"):
        print("Contagens por coleção (total | demonstrativos):")
        for name, total in report["contagens"].items():
            demo = report.get("demonstrativos", {}).get(name, 0)
            print(f"  {name}: {total} | {demo}")
    if report.get("perfis_medicos") is not None:
        print(
            "Perfis técnicos: "
            f"medicos={report.get('perfis_medicos', 0)} "
            f"ativos={report.get('medicos_ativos', 0)} "
            f"demo_explicit={report.get('medicos_demo_explicit', 0)} "
            f"demo_legado={report.get('medicos_demo_legado', 0)} "
            f"usuarios_medico={report.get('usuarios_medico', 0)} "
            f"usuarios_paciente={report.get('usuarios_paciente', 0)}"
        )
    if report.get("colecoes_faltantes"):
        print("Coleções ausentes: " + ", ".join(report["colecoes_faltantes"]))
    if report.get("schema_problemas"):
        print("Problemas de esquema:")
        for problem in report["schema_problemas"]:
            print(f"  - {problem}")
    relationships = report.get("relacionamentos_demo") or {}
    broken = {
        key: value
        for key, value in relationships.items()
        if key.endswith(("_sem_paciente", "_sem_medico", "_sem_clinica", "_sem_destinatario"))
        and value
    }
    if broken:
        print(
            "Aviso: vínculos demonstrativos quebrados (somente contagens): "
            + ", ".join(f"{key}={value}" for key, value in broken.items())
        )
    if report.get("indices_agendamentos_ausentes"):
        print(
            "Aviso: índices de agendamento ausentes (o app os cria no startup): "
            + ", ".join(report["indices_agendamentos_ausentes"])
        )
    print(f"Código de saída: {exit_code}")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser(
        description="Diagnóstico somente leitura da integração CallMed + MongoDB."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emite relatório JSON (sem dados pessoais/credenciais).",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=4000,
        help="Timeout de conexão/seleção em milissegundos (padrão: 4000).",
    )
    args = parser.parse_args(argv)
    timeout_ms = max(1000, args.timeout_ms)
    report, exit_code = run(timeout_ms=timeout_ms)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_human(report, exit_code)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
