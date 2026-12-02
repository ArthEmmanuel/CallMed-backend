import os
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from scripts.seed_demo_agenda import (
    clean_demo,
    require_demo_environment,
    upsert_demo,
)

with patch.dict(os.environ, {"SECRET_KEY": "test-secret-key-for-callmed"}):
    from app import create_app

from services.demo_fixtures import (
    DEMO_PASSWORD,
    DEMO_SCOPE,
    SEED_VERSION,
    build_demo_fixtures,
    seed_in_memory,
)
from test_backend import InMemoryRepository


class DemoFixturesTests(unittest.TestCase):
    def test_fixtures_are_fictional_deterministic_and_related(self):
        first = build_demo_fixtures(date(2026, 1, 15))
        second = build_demo_fixtures(date(2026, 1, 15))
        for fixtures in (first, second):
            for user in fixtures["usuarios"]:
                user["senha"] = "<hash>"
        self.assertEqual(first, second)

        for records in first.values():
            for record in records:
                self.assertNotIn("isDemo", record)
                self.assertEqual(record["dataOrigin"], "demo")
                self.assertEqual(record["demoScope"], DEMO_SCOPE)
                self.assertTrue(record["demoCode"].startswith("DEMO-"))

        user_ids = {item["id"] for item in first["usuarios"]}
        patient_ids = {item["id"] for item in first["pacientes"]}
        doctor_ids = {item["id"] for item in first["medicos"]}
        clinic_ids = {item["id"] for item in first["clinicas"]}
        appointment_ids = {item["id"] for item in first["agendamentos"]}

        for patient in first["pacientes"]:
            self.assertIn(patient["usuarioId"], user_ids)
        for doctor in first["medicos"]:
            self.assertIn(doctor["usuarioId"], user_ids)
            self.assertIn(doctor["clinicaId"], clinic_ids)
            self.assertTrue(doctor["modalidades"])
            self.assertEqual(doctor["modalidade"], doctor["modalidades"])
        modality_sets = {
            tuple(sorted(doctor["modalidades"]))
            for doctor in first["medicos"]
        }
        self.assertIn(("ONLINE",), modality_sets)
        self.assertIn(("PRESENCIAL",), modality_sets)
        self.assertIn(("ONLINE", "PRESENCIAL"), modality_sets)
        for appointment in first["agendamentos"]:
            self.assertIn(appointment["pacienteId"], patient_ids)
            self.assertIn(appointment["medicoId"], doctor_ids)
            self.assertIn(appointment["clinicaId"], clinic_ids)
        for notification in first["notificacoes"]:
            self.assertIn(notification["usuarioId"], user_ids)
            self.assertIn(notification["referenciaId"], appointment_ids)

        self.assertGreaterEqual(sum(1 for item in first["usuarios"] if item["tipo"] == "admin"), 2)
        self.assertGreaterEqual(len(first["medicos"]), 4)
        self.assertGreaterEqual(len(first["pacientes"]), 6)
        self.assertGreaterEqual(len(first["agendamentos"]), 12)
        self.assertTrue(first["notificacoes"])
        self.assertTrue(first["logs"])
        self.assertTrue(first["triagens"])

    def test_seed_in_memory_is_idempotent_and_keeps_non_demo_records(self):
        repository = InMemoryRepository()
        original_user = repository.get_by_id("usuarios", 1)
        original_appointment = repository.get_by_id("agendamentos", 1)

        first = seed_in_memory(repository, date(2026, 1, 15))
        total_after_first = {
            name: len(repository.get_all(name)) for name in first
        }
        second = seed_in_memory(repository, date(2026, 1, 15))
        total_after_second = {
            name: len(repository.get_all(name)) for name in second
        }

        self.assertTrue(any(count > 0 for count in first.values()))
        self.assertTrue(all(count == 0 for count in second.values()))
        self.assertEqual(total_after_first, total_after_second)
        self.assertEqual(repository.get_by_id("usuarios", 1), original_user)
        self.assertEqual(
            repository.get_by_id("agendamentos", 1), original_appointment
        )

    def test_seeded_accounts_can_authenticate_and_read_their_data(self):
        repository = InMemoryRepository()
        seed_in_memory(repository, date.today())
        app = create_app(
            repository=repository,
            config_overrides={
                "SECRET_KEY": "test-secret-key-for-callmed",
                "TOKEN_MAX_AGE_SECONDS": 3600,
                "DEMO_LOGIN_ENABLED": False,
            },
        )
        client = app.test_client()

        scenarios = (
            (
                "admin.qa1@callmed.test",
                "/api/usuarios",
                lambda payload: any(
                    item.get("email") == "admin.qa1@callmed.test"
                    for item in payload
                ),
            ),
            (
                "paciente.qa1@callmed.test",
                "/api/agendamentos",
                lambda payload: any(
                    "Consulta de acompanhamento" in str(item.get("observacoes", ""))
                    for item in payload
                ),
            ),
            (
                "medico.qa1@callmed.test",
                "/api/notificacoes",
                lambda payload: any(
                    "registrada na agenda" in str(item.get("mensagem", ""))
                    for item in payload
                ),
            ),
        )
        for email, endpoint, assertion in scenarios:
            with self.subTest(email=email):
                login = client.post(
                    "/api/login",
                    json={"email": email, "senha": DEMO_PASSWORD},
                )
                self.assertEqual(login.status_code, 200, login.get_data(as_text=True))
                token = login.get_json()["token"]
                response = client.get(
                    endpoint,
                    headers={"Authorization": f"Bearer {token}"},
                )
                self.assertEqual(
                    response.status_code, 200, response.get_data(as_text=True)
                )
                self.assertTrue(assertion(response.get_json()))


class FakeCollection:
    def __init__(self, documents):
        self.documents = list(documents)

    def delete_many(self, demo_filter):
        clauses = demo_filter["$or"]
        kept = []
        removed = 0
        for document in self.documents:
            marked = (
                document.get("dataOrigin") == "demo"
                or document.get("isDemo") is True
                or str(document.get("demoCode", "")).startswith("DEMO-")
            )
            if marked:
                removed += 1
            else:
                kept.append(document)
        self.documents = kept
        return SimpleNamespace(deleted_count=removed)


class UpsertCollection:
    def __init__(self):
        self.documents = []

    def find_one(self, query):
        return None

    def insert_one(self, document):
        self.documents.append(document)
        return SimpleNamespace(inserted_id=len(self.documents))


class DemoSeedSafetyTests(unittest.TestCase):
    def test_seed_environment_guards(self):
        with patch.dict(
            os.environ,
            {
                "ENVIRONMENT": "production",
                "ALLOW_DEMO_DATA": "true",
                "MONGO_URI": "mongodb://test-only",
                "DB_NAME": "callmed_test",
            },
            clear=True,
        ):
            with self.assertRaisesRegex(RuntimeError, "produção"):
                require_demo_environment()

        with patch.dict(
            os.environ,
            {"MONGO_URI": "mongodb://test-only", "DB_NAME": "callmed_test"},
            clear=True,
        ):
            with self.assertRaisesRegex(RuntimeError, "ALLOW_DEMO_DATA"):
                require_demo_environment()

        with patch.dict(
            os.environ,
            {
                "ALLOW_DEMO_DATA": "true",
                "MONGO_URI": "mongodb://test-only",
                "DB_NAME": "callmed",
            },
            clear=True,
        ):
            with self.assertRaisesRegex(RuntimeError, "produção"):
                require_demo_environment()

    def test_render_and_production_uri_are_blocked(self):
        with patch.dict(
            os.environ,
            {
                "RENDER": "true",
                "ALLOW_DEMO_DATA": "true",
                "MONGO_URI": "mongodb://test-only",
                "DB_NAME": "callmed_test",
            },
            clear=True,
        ):
            with self.assertRaisesRegex(RuntimeError, "produção"):
                require_demo_environment()

        with patch.dict(
            os.environ,
            {
                "ALLOW_DEMO_DATA": "true",
                "MONGO_URI": "mongodb://callmed-prod.example.net",
                "DB_NAME": "callmed_test",
            },
            clear=True,
        ):
            with self.assertRaisesRegex(RuntimeError, "produção"):
                require_demo_environment()

    def test_upsert_keeps_fixtures_operational(self):
        collection = UpsertCollection()
        upsert_demo(
            collection,
            "DEMO-MED-001",
            {"id": 9630, "nome": "Médico fictício"},
        )
        document = collection.documents[0]
        self.assertNotIn("isDemo", document)
        self.assertEqual(document["dataOrigin"], "demo")
        self.assertEqual(document["seedVersion"], SEED_VERSION)

    def test_clean_removes_only_fictitious_documents(self):
        database = SimpleNamespace(
            usuarios=FakeCollection(
                [
                    {"id": 1, "email": "real@example.com"},
                    {"id": 9701, "dataOrigin": "demo", "demoCode": "DEMO-ADM-USER-001"},
                    {"id": 9702, "isDemo": True},
                ]
            )
        )
        with patch(
            "scripts.seed_demo_agenda.DEMO_COLLECTIONS", ("usuarios",)
        ):
            removed = clean_demo(database)

        self.assertEqual(removed["usuarios"], 2)
        self.assertEqual(
            database.usuarios.documents,
            [{"id": 1, "email": "real@example.com"}],
        )


if __name__ == "__main__":
    unittest.main()
