"""Jornadas completas e fluxos negativos executados sobre dados fictícios.

Os testes usam o repositório em memória e contas criadas pelo conjunto
determinístico de fixtures; nenhuma conexão com MongoDB é estabelecida.
"""

import os
import unittest
from datetime import date, timedelta
from unittest.mock import patch

with patch.dict(os.environ, {"SECRET_KEY": "test-secret-key-for-callmed"}):
    from app import create_app

from services.demo_fixtures import DEMO_PASSWORD, seed_in_memory
from test_backend import InMemoryRepository


def criar_app(repository, **overrides):
    config = {
        "SECRET_KEY": "test-secret-key-for-callmed",
        "TOKEN_MAX_AGE_SECONDS": 3600,
        "DEMO_LOGIN_ENABLED": False,
    }
    config.update(overrides)
    return create_app(repository=repository, config_overrides=config)


def autenticar(client, email, senha=DEMO_PASSWORD):
    response = client.post("/api/login", json={"email": email, "senha": senha})
    assert response.status_code == 200, response.get_data(as_text=True)
    return {"Authorization": f"Bearer {response.get_json()['token']}"}


def proxima_segunda(dias=30):
    target = date.today() + timedelta(days=dias)
    while target.isoweekday() != 1:
        target += timedelta(days=1)
    return target.isoformat()


class DemoJourneyTests(unittest.TestCase):
    def setUp(self):
        self.repository = InMemoryRepository()
        seed_in_memory(self.repository)
        self.app = criar_app(self.repository)
        self.client = self.app.test_client()
        self.admin_headers = autenticar(self.client, "admin.qa1@callmed.test")
        self.patient_headers = autenticar(self.client, "paciente.qa1@callmed.test")
        self.doctor_headers = autenticar(self.client, "medico.qa1@callmed.test")

    def test_jornada_paciente_agenda_confirmacao_e_notificacao(self):
        doctor = self.repository.find_by_field("medicos", "demoCode", "DEMO-MED-001")
        patient = self.repository.find_by_field(
            "pacientes", "demoCode", "DEMO-PAC-001"
        )
        booking_date = proxima_segunda(35)
        payload = {
            "pacienteId": patient["id"],
            "medicoId": doctor["id"],
            "data": booking_date,
            "hora": "09:00",
            "clientRequestId": "jornada-qa-001",
        }

        created = self.client.post(
            "/api/agendamentos", json=payload, headers=self.patient_headers
        )
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        appointment = created.get_json()
        self.assertEqual(appointment["status"], "pendente_confirmacao")
        appointment_id = appointment["id"]

        repeated = self.client.post(
            "/api/agendamentos", json=payload, headers=self.patient_headers
        )
        self.assertEqual(repeated.status_code, 200, repeated.get_data(as_text=True))
        self.assertEqual(repeated.get_json()["id"], appointment_id)

        patient_attempt = self.client.put(
            f"/api/agendamentos/{appointment_id}",
            json={"status": "confirmada"},
            headers=self.patient_headers,
        )
        self.assertEqual(patient_attempt.status_code, 403)

        confirmed = self.client.put(
            f"/api/agendamentos/{appointment_id}",
            json={"status": "confirmada"},
            headers=self.admin_headers,
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.get_data(as_text=True))
        self.assertEqual(confirmed.get_json()["status"], "confirmada")

        doctor_agenda = self.client.get(
            "/api/agendamentos", headers=self.doctor_headers
        )
        self.assertEqual(doctor_agenda.status_code, 200)
        self.assertIn(
            appointment_id, [item["id"] for item in doctor_agenda.get_json()]
        )

        notifications = self.client.get(
            "/api/notificacoes", headers=self.patient_headers
        )
        self.assertEqual(notifications.status_code, 200)
        confirmation = next(
            (
                item
                for item in notifications.get_json()
                if item.get("referenciaId") == appointment_id
                and item.get("tipo") == "confirmacao"
            ),
            None,
        )
        self.assertIsNotNone(confirmation)

        marked = self.client.patch(
            f"/api/notificacoes/{confirmation['id']}/lida",
            headers=self.patient_headers,
        )
        self.assertEqual(marked.status_code, 200, marked.get_data(as_text=True))
        self.assertTrue(marked.get_json()["lida"])

    def test_demo_login_prefere_contas_canonicas(self):
        app = criar_app(self.repository, DEMO_LOGIN_ENABLED=True)
        client = app.test_client()
        expected = {
            "admin": "admin.qa1@callmed.test",
            "doctor": "medico.qa1@callmed.test",
            "patient": "paciente.qa1@callmed.test",
        }
        for role, email in expected.items():
            with self.subTest(role=role):
                response = client.post(f"/api/demo-login/{role}")
                self.assertEqual(
                    response.status_code, 200, response.get_data(as_text=True)
                )
                self.assertEqual(response.get_json()["usuario"]["email"], email)

    def test_cadastro_publico_e_listagem_administrativa(self):
        email = "jornada.nova@callmed.test"
        registration = {
            "nome": "Paciente Jornada",
            "email": email,
            "senha": DEMO_PASSWORD,
            "tipo": "paciente",
        }

        created = self.client.post("/api/cadastro", json=registration)
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        new_headers = autenticar(self.client, email)

        duplicate = self.client.post("/api/cadastro", json=registration)
        self.assertEqual(duplicate.status_code, 409)

        users = self.client.get("/api/usuarios", headers=self.admin_headers)
        self.assertEqual(users.status_code, 200)
        self.assertIn(email, [item.get("email") for item in users.get_json()])

        profile = self.client.get("/api/auth/me", headers=new_headers)
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.get_json()["email"], email)

    def test_configuracao_publica_informa_estado_do_demo_login(self):
        disabled = self.client.get("/api/public-config")
        self.assertEqual(disabled.status_code, 200)
        self.assertFalse(disabled.get_json()["demoLoginEnabled"])

        enabled = criar_app(self.repository, DEMO_LOGIN_ENABLED=True).test_client()
        response = enabled.get("/api/public-config")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["demoLoginEnabled"])

    def test_dados_ficticios_sao_operacionais(self):
        seeded = self.repository.find_by_field(
            "agendamentos", "demoCode", "DEMO-AGD-007"
        )
        self.assertIsNotNone(seeded)
        self.assertNotIn("isDemo", seeded)
        self.assertEqual(seeded.get("dataOrigin"), "demo")
        self.assertNotIn(
            seeded.get("status"), ("cancelado", "recusado", "concluido")
        )

        patient_headers = self.patient_headers
        doctor_headers = autenticar(self.client, "medico.qa3@callmed.test")
        for headers in (patient_headers, doctor_headers):
            response = self.client.get("/api/agendamentos", headers=headers)
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            self.assertIn(
                seeded["id"], [item["id"] for item in response.get_json()]
            )

        summary = self.client.get(
            "/api/profissional/resumo", headers=doctor_headers
        )
        self.assertEqual(summary.status_code, 200, summary.get_data(as_text=True))

        notifications = self.client.get(
            "/api/notificacoes", headers=patient_headers
        )
        self.assertEqual(
            notifications.status_code, 200, notifications.get_data(as_text=True)
        )
        self.assertTrue(
            any(
                item.get("referenciaId") == seeded["id"]
                for item in notifications.get_json()
            )
        )

        conflict = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": self.repository.find_by_field(
                    "pacientes", "demoCode", "DEMO-PAC-001"
                )["id"],
                "medicoId": seeded["medicoId"],
                "data": seeded["data"],
                "hora": seeded["hora"],
                "clientRequestId": "jornada-qa-conflito-ficticio",
            },
            headers=self.patient_headers,
        )
        self.assertIn(conflict.status_code, (400, 409), conflict.get_data(as_text=True))

    def test_fluxos_negativos_e_autorizacao(self):
        self.assertEqual(
            self.client.post(
                "/api/login",
                json={"email": "paciente.qa1@callmed.test", "senha": "senha-errada"},
            ).status_code,
            401,
        )
        self.assertEqual(self.client.post("/api/cadastro", json={}).status_code, 400)
        self.assertEqual(
            self.client.get("/api/agendamentos").status_code, 401
        )
        self.assertEqual(
            self.client.get(
                "/api/usuarios", headers=self.patient_headers
            ).status_code,
            403,
        )
        missing = self.client.get(
            "/api/pacientes/999999", headers=self.admin_headers
        )
        self.assertEqual(missing.status_code, 404)

    def test_agendamento_indisponivel_e_conflito_de_horario(self):
        doctor = self.repository.find_by_field("medicos", "demoCode", "DEMO-MED-001")
        patient = self.repository.find_by_field(
            "pacientes", "demoCode", "DEMO-PAC-001"
        )
        booking_date = proxima_segunda(42)
        base = {
            "pacienteId": patient["id"],
            "medicoId": doctor["id"],
            "data": booking_date,
        }

        outside_hours = self.client.post(
            "/api/agendamentos",
            json={**base, "hora": "20:00", "clientRequestId": "jornada-qa-fora"},
            headers=self.patient_headers,
        )
        self.assertIn(outside_hours.status_code, (400, 409))

        first = self.client.post(
            "/api/agendamentos",
            json={**base, "hora": "10:00", "clientRequestId": "jornada-qa-slot-1"},
            headers=self.patient_headers,
        )
        self.assertEqual(first.status_code, 201, first.get_data(as_text=True))

        conflict = self.client.post(
            "/api/agendamentos",
            json={**base, "hora": "10:00", "clientRequestId": "jornada-qa-slot-2"},
            headers=self.patient_headers,
        )
        self.assertIn(conflict.status_code, (400, 409))

    def test_token_expirado_e_repositorio_isolado(self):
        expired_repository = InMemoryRepository()
        seed_in_memory(expired_repository)
        expired_app = criar_app(
            expired_repository, TOKEN_MAX_AGE_SECONDS=-1
        )
        expired_client = expired_app.test_client()
        headers = autenticar(expired_client, "paciente.qa1@callmed.test")
        self.assertEqual(
            expired_client.get("/api/auth/me", headers=headers).status_code, 401
        )

        self.assertEqual(
            self.repository.find_by_field(
                "usuarios", "email", "admin@AgendaMed.com"
            )["email"],
            "admin@AgendaMed.com",
        )


if __name__ == "__main__":
    unittest.main()
