"""Seed idempotente da base demonstrativa CallMed (dados 100% fictícios).

Persiste profissionais, clínicas, especialidades e disponibilidades futuras
marcadas como ``is_demo=true``. Reexecução segura: cria o que falta, atualiza
os registros demonstrativos controlados pelo seed, preserva registros reais,
usuários e agendamentos reais, nunca duplica, nunca apaga.

Uso (CLI compatível com Flask/Mongo):

    # verifica ambiente e o plano, sem escrever nada
    python scripts/seed_demo_data.py --dry-run

    # aplica (exige habilitação explícita)
    ENABLE_DEMO_DATA=true python scripts/seed_demo_data.py

    # verifica integridade referencial dos registros demo (sem escrever)
    python scripts/seed_demo_data.py --verify

Controle de ambiente (``ENABLE_DEMO_DATA``; alias ``ALLOW_DEMO_DATA``):

- desenvolvimento: permitido;
- staging/homologação: permitido;
- produção real: desativado por padrão; ambiente público de demonstração
  exige habilitação explícita (``ENABLE_DEMO_DATA=true``) e mantém os
  indicadores de dados fictícios visíveis.
- Nunca executa automaticamente no startup.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from repositories.database_module import load_database_module  # noqa: E402
from services.demo_dataset import (  # noqa: E402
    DEMO_COLLECTIONS,
    DEMO_SCOPE,
    build_demo_dataset,
    counts,
)

TRUTHY = {"true", "1", "yes", "on"}
PROD_ENVS = {"production", "prod", "railway-production", "live"}
STAGING_ENVS = {"staging", "stage", "homolog", "homologation", "qa", "test"}


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().casefold() in TRUTHY


def _environment() -> str:
    return (
        os.getenv("ENVIRONMENT")
        or os.getenv("ENV")
        or os.getenv("RAILWAY_ENVIRONMENT")
        or os.getenv("FLASK_ENV")
        or "development"
    ).strip().casefold()


def demo_data_enabled() -> bool:
    return _flag("ENABLE_DEMO_DATA") or _flag("ALLOW_DEMO_DATA")


def require_demo_environment() -> None:
    env = _environment()
    enabled = demo_data_enabled()
    if env in PROD_ENVS and not enabled:
        raise RuntimeError(
            "Seed demonstrativo bloqueado em produção real. "
            "Ambiente público de demonstração exige ENABLE_DEMO_DATA=true explícito."
        )
    if not enabled and env not in STAGING_ENVS and env not in {"development", "dev", "local", ""}:
        raise RuntimeError("Defina ENABLE_DEMO_DATA=true para habilitar dados fictícios.")
    # produção real SEMPRE exige habilitação explícita
    if env in PROD_ENVS and not _flag("ENABLE_DEMO_DATA") and not _flag("ALLOW_DEMO_DATA"):
        raise RuntimeError("Produção real: dados demonstrativos desativados.")
    if not enabled:
        raise RuntimeError("Defina ENABLE_DEMO_DATA=true (ou ALLOW_DEMO_DATA=true).")
    if not os.getenv("MONGO_URI"):
        raise RuntimeError("MONGO_URI é obrigatório para aplicar o seed em MongoDB.")


def _is_real(record: dict) -> bool:
    return not (
        record.get("is_demo") is True
        or record.get("isDemo") is True
        or str(record.get("origem", "")).strip().casefold() == "demo"
        or str(record.get("dataOrigin", "")).strip().casefold() == "demo"
        or str(record.get("demoCode", "")).strip().upper().startswith("DEMO-")
    )


def upsert_demo(collection, code: str, document: dict, session=None) -> None:
    """Upsert por ``demoCode``; nunca sobrescreve registro não fictício."""
    existing = collection.find_one({"demoCode": code}, session=session)
    marked = {k: v for k, v in document.items() if k not in {"_id"}}
    if existing is None:
        # conflito de ID com registro real → não sobrescrever
        if document.get("id") is not None:
            conflict = collection.find_one({"id": document["id"]}, session=session)
            if conflict is not None and _is_real(conflict):
                raise RuntimeError(
                    f"ID {document['id']} pertence a registro não fictício; seed não sobrescreve."
                )
        collection.insert_one(marked, session=session)
        return
    if _is_real(existing):
        raise RuntimeError(f"Registro {code} não é fictício; não será sobrescrito.")
    marked.pop("_id", None)
    collection.replace_one({"_id": existing["_id"]}, marked, session=session)


def seed(database, today: date | None = None, dry_run: bool = False) -> dict[str, int]:
    fixtures = build_demo_dataset(today)
    counts_out = {name: 0 for name in DEMO_COLLECTIONS}

    client = getattr(database, "client", None)
    session = None
    if not dry_run and client is not None:
        try:
            session = client.start_session()
        except Exception:
            session = None

    def _apply(s=None) -> None:
        for collection_name in DEMO_COLLECTIONS:
            collection = getattr(database, collection_name, None)
            if collection is None and getattr(database, "db", None) is not None:
                collection = database.db[collection_name]
            if collection is None:
                raise RuntimeError(f"Coleção de destino não existe: {collection_name}")
            for record in fixtures.get(collection_name, []):
                if not dry_run:
                    upsert_demo(collection, record["demoCode"], record, session=s)
                counts_out[collection_name] += 1

    if session is not None and not dry_run:
        try:
            with session:
                with session.start_transaction():
                    _apply(session)
                return counts_out
        except Exception:
            # repetição idempotente; sem suporte a transação (ex.: standalone) tenta sem sessão
            counts_out = {name: 0 for name in DEMO_COLLECTIONS}
            _apply(None)
            return counts_out
    _apply(None)
    return counts_out


def verify(database) -> dict[str, int]:
    """Integridade referencial mínima dos registros fictícios (não escreve)."""
    db = getattr(database, "db", database)
    esp_ids = {str(x.get("id")) for x in db["especialidades"].find({"demoCode": {"$regex": "^DEMO-"}})}
    clinica_ids = {str(x.get("id")) for x in db["clinicas"].find({"demoCode": {"$regex": "^DEMO-"}})}
    medico_ids = {str(x.get("id")) for x in db["medicos"].find({"demoCode": {"$regex": "^DEMO-"}})}
    for m in db["medicos"].find({"demoCode": {"$regex": "^DEMO-"}}):
        for spec in [m.get("especialidade"), *(m.get("especialidades") or [])]:
            if isinstance(spec, str) and spec:
                names = {str(x.get("nome")) for x in db["especialidades"].find({})}
                if spec not in names:
                    raise RuntimeError(f"Profissional {m.get('id')} sem especialidade válida: {spec}")
        for cid in m.get("clinicaIds") or []:
            if str(cid) not in clinica_ids and (m.get("modalidades") or []) and "PRESENCIAL" in (m.get("modalidades") or []):
                # clínica fictícia própria permitida se presencial; não exigir clínica p/ online
                if str(cid) not in clinica_ids:
                    raise RuntimeError(f"Profissional {m.get('id')} vinculado a clínica inexistente: {cid}")
    for d in db["disponibilidades"].find({"demoCode": {"$regex": "^DEMO-"}}):
        if str(d.get("medicoId")) not in medico_ids:
            raise RuntimeError(f"Disponibilidade {d.get('id')} sem profissional fictício.")
    return {
        "profissionais": len(medico_ids),
        "clinicas": len(clinica_ids),
        "especialidades": len(esp_ids),
        "disponibilidades_futuras": db["disponibilidades"].count_documents({"demoCode": {"$regex": "^DEMO-"}}),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Seed demonstrativo CallMed (idempotente).")
    parser.add_argument("--dry-run", action="store_true", help="Mostra o plano sem escrever.")
    parser.add_argument("--verify", action="store_true", help="Verifica integridade sem escrever.")
    args = parser.parse_args(argv)

    print(f"Ambiente: {_environment()} | ENABLE_DEMO_DATA={demo_data_enabled()} | escopo {DEMO_SCOPE}")
    print("Plano (registros fictícios controlados pelo seed):")
    for key, value in counts().items():
        print(f"  {key}: {value}")

    if args.dry_run:
        print("Dry-run: nenhuma escrita realizada.")
        return 0

    if not args.verify:
        require_demo_environment()

    module = load_database_module(
        mongo_uri=os.getenv("MONGO_URI"),
        db_name=(os.getenv("DB_NAME") or "callmed_test").strip(),
    )
    database = module.db

    if args.verify:
        info = verify(database)
        print("Verificação (nenhuma escrita):")
        for key, value in info.items():
            print(f"  {key}: {value}")
        return 0

    result = seed(database)
    print("Seed aplicado (idempotente; registros reais preservados):")
    for key, value in result.items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
