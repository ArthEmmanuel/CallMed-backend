import os
import json
import unittest
from urllib.error import HTTPError
from copy import deepcopy
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

with patch.dict(os.environ, {"SECRET_KEY": "test-secret-key-for-callmed"}):
    from app import create_app

from repositories.database_module import load_database_module
from repositories.mongo_repository import MongoRepository
from services.triage_rules import (
    classify_categories,
    detect_urgent_signals,
    infer_fields,
)
from services.ai_provider import (
    AIProviderError,
    OpenAIProvider,
    create_ai_provider,
    validate_interpretation,
)
from services.errors import ServiceError
from services.triage_service import TriageService
from werkzeug.security import check_password_hash


class InMemoryRepository:
    def __init__(self):
        self.collections = {
            "usuarios": [
                {
                    "id": 1,
                    "nome": "Helena",
                    "email": "admin@AgendaMed.com",
                    "senha": "123456",
                    "tipo": "clinica",
                    "tipoClinica": "admin",
                },
                {
                    "id": 2,
                    "nome": "Dr. Altemar",
                    "email": "altemar@clinica.com",
                    "senha": "123456",
                    "tipo": "clinica",
                    "tipoClinica": "medico",
                },
                {
                    "id": 3,
                    "nome": "Sabrina",
                    "email": "sabrina@AgendaMed.com",
                    "senha": "123456",
                    "tipo": "paciente",
                },
            ],
            "medicos": [
                {
                    "id": 2,
                    "nome": "Dr. Altemar",
                    "especialidade": "Clínica Geral",
                    "crm": "123456-SP",
                    "telefone": "(11) 99999-9999",
                    "email": "altemar@clinica.com",
                    "status": "ativo",
                    "agenda": {
                        "duracaoConsultaMinutos": 30,
                        "horariosSemana": {
                            str(day): [
                                {"inicio": "08:00", "fim": "12:00"},
                                {"inicio": "13:00", "fim": "17:00"},
                            ]
                            for day in range(1, 8)
                        },
                    },
                },
                {
                    "id": 4,
                    "nome": "Dra. Ana Souza",
                    "especialidade": "Cardiologia",
                    "crm": "654321-SP",
                    "telefone": "(11) 98888-7777",
                    "email": "ana@AgendaMed.com",
                    "status": "ativo",
                    "agenda": {
                        "duracaoConsultaMinutos": 30,
                        "horariosSemana": {
                            str(day): [
                                {"inicio": "08:00", "fim": "12:00"},
                                {"inicio": "13:00", "fim": "17:00"},
                            ]
                            for day in range(1, 8)
                        },
                    },
                },
            ],
            "pacientes": [
                {
                    "id": 3,
                    "nome": "Sabrina",
                    "data_nascimento": "1990-04-12",
                    "telefone": "(11) 98888-9999",
                    "email": "sabrina@AgendaMed.com",
                    "usuarioId": 3,
                    "status": "ativo",
                }
            ],
            "agendamentos": [
                {
                    "id": 1,
                    "paciente_id": 3,
                    "medico_id": 2,
                    "data": "2025-10-15",
                    "hora": "14:00",
                    "status": "Confirmado",
                }
            ],
            "clinicas": [],
            "especialidades": [
                {"id": 1, "nome": "Otorrinolaringologia"},
                {"id": 2, "nome": "Dermatologia"},
                {"id": 3, "nome": "Cardiologia"},
                {"id": 4, "nome": "Clínica Geral"},
                {"id": 5, "nome": "Ortopedia"},
                {"id": 6, "nome": "Oftalmologia"},
                {"id": 7, "nome": "Pediatria"},
            ],
            "configuracoes_usuario": [],
            "triagens": [],
            "notificacoes": [],
            "logs": [
                {
                    "id": 1,
                    "paciente_id": 3,
                    "medico_id": 2,
                    "data": "2025-09-20",
                    "descricao": "Consulta de rotina.",
                }
            ],
        }
        self.documents = {
            "configuracoes": {"tema": "light", "notificacoes": True}
        }

    def get_all(self, collection):
        return deepcopy(self.collections.get(collection, []))

    def get_by_id(self, collection, record_id):
        return next(
            (
                deepcopy(record)
                for record in self.collections.get(collection, [])
                if str(record.get("id")) == str(record_id)
            ),
            None,
        )

    def find_by_field(self, collection, field, value):
        return next(
            (
                deepcopy(record)
                for record in self.collections.get(collection, [])
                if (
                    str(record.get(field, "")).casefold()
                    == str(value).casefold()
                    if field == "email"
                    else str(record.get(field)) == str(value)
                )
            ),
            None,
        )

    def insert(self, collection, record):
        self.collections.setdefault(collection, []).append(deepcopy(record))
        return deepcopy(record)

    def replace(self, collection, record):
        records = self.collections.setdefault(collection, [])
        for index, existing in enumerate(records):
            if existing.get("id") == record.get("id"):
                records[index] = deepcopy(record)
                return
        records.append(deepcopy(record))

    def delete(self, collection, record_id):
        records = self.collections.setdefault(collection, [])
        for record in records:
            if str(record.get("id")) == str(record_id):
                records.remove(record)
                return True
        return False

    def delete_by_field(self, collection, field, value):
        records = self.collections.setdefault(collection, [])
        original_count = len(records)
        records[:] = [
            record
            for record in records
            if str(record.get(field)) != str(value)
        ]
        return original_count - len(records)

    def get_document(self, collection):
        if collection == "config":
            collection = "configuracoes"
        return deepcopy(self.documents.get(collection, {}))

    def save_document(self, collection, document):
        if collection == "config":
            collection = "configuracoes"
        self.documents[collection] = deepcopy(document)

    def replace_document(self, collection, document):
        if collection == "config":
            collection = "configuracoes"
        self.documents[collection] = deepcopy(document)

    def delete_document(self, collection):
        if collection == "config":
            collection = "configuracoes"
        return self.documents.pop(collection, None) is not None


class BackendTests(unittest.TestCase):
    def setUp(self):
        repository = InMemoryRepository()
        self.repository = repository
        self.app = create_app(
            repository=repository,
            config_overrides={
                "SECRET_KEY": "test-secret-key-for-callmed",
                "TOKEN_MAX_AGE_SECONDS": 3600,
                "DEMO_LOGIN_ENABLED": False,
            },
        )
        self.client = self.app.test_client()
        login = self.client.post(
            "/api/login",
            json={"email": "admin@AgendaMed.com", "senha": "123456"},
        )
        self.assertEqual(login.status_code, 200)
        self.client.environ_base["HTTP_AUTHORIZATION"] = (
            f"Bearer {login.get_json()['token']}"
        )

    def test_public_directory_lists_active_doctors_and_clinics_without_token(self):
        public_client = self.app.test_client()
        self.repository.insert(
            "clinicas",
            {
                "id": "clinic-active",
                "nome": "Clínica Ativa",
                "status": "ativo",
            },
        )
        self.repository.insert(
            "clinicas",
            {
                "id": "clinic-inactive",
                "nome": "Clínica Inativa",
                "status": "inativo",
            },
        )
        self.repository.insert(
            "medicos",
            {
                "id": "doctor-inactive",
                "nome": "Dra. Inativa",
                "especialidade": "Cardiologia",
                "status": "inativo",
            },
        )

        doctors = public_client.get("/api/medicos")
        clinics = public_client.get("/api/clinicas")

        self.assertEqual(doctors.status_code, 200)
        self.assertTrue(doctors.get_json())
        self.assertNotIn(
            "doctor-inactive",
            [item["id"] for item in doctors.get_json()],
        )
        self.assertEqual(clinics.status_code, 200)
        self.assertEqual(
            [item["id"] for item in clinics.get_json()],
            ["clinic-active"],
        )

    def test_traditional_matchmaking_without_filters_returns_active_doctors(self):
        result = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "pagina": 1,
                "porPagina": 20,
            },
        )

        self.assertEqual(result.status_code, 200, result.get_data(as_text=True))
        payload = result.get_json()
        self.assertGreater(len(payload["recomendacoes"]), 0)

    def create_pending_triage(
        self,
        complaint="estou com palpitacoes desde ontem",
        client=None,
        headers=None,
    ):
        request_client = client or self.client
        created = request_client.post(
            "/api/triagem/conversas",
            json={"pacienteId": 3},
            headers=headers,
        )
        self.assertEqual(created.status_code, 201)
        conversation_id = created.get_json()["id"]
        response = None
        response = request_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": complaint},
            headers=headers,
        )
        self.assertEqual(response.status_code, 200)
        message_by_field = {
            "safety_screen": "não",
            "localizacao": "no local que informei",
            "duracao": "desde ontem",
            "frequencia": "aparece e passa",
            "circunstancias": "não percebi uma situação específica",
            "intensidade": "moderada",
            "evolucao": "continua igual",
            "associados": "nenhum",
            "impacto": "não tem atrapalhado",
            "confirmar_resumo": "sim",
            "data_desejada": "sem preferência",
            "periodo": "sem preferência",
            "modalidade": "sem preferência",
            "localizacao_match": "pular",
            "genero_profissional_match": "pular",
        }
        while response.get_json()["estado"] != "pending_matchmaking":
            waiting_for = response.get_json().get("aguardando")
            message = message_by_field.get(waiting_for)
            if message is None:
                raise AssertionError(f"Unexpected triage question: {waiting_for}")
            response = request_client.post(
                f"/api/triagem/conversas/{conversation_id}/mensagens",
                json={"mensagem": message},
                headers=headers,
            )
            self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["estado"], "pending_matchmaking")
        return response.get_json()

    def test_health(self):
        resp = self.client.get('/api/health')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()['message'], 'CallMed API funcionando')
        self.assertIn('status', resp.get_json())

    def test_cors_allows_local_react_frontend(self):
        response = self.client.options(
            "/api/login",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

        self.assertEqual(
            response.headers.get("Access-Control-Allow-Origin"),
            "http://localhost:5173",
        )
        allowed_headers = response.headers.get("Access-Control-Allow-Headers", "").lower()
        self.assertIn("authorization", allowed_headers)
        self.assertIn("content-type", allowed_headers)

    def test_demo_app_is_isolated_and_allows_only_configured_cors_origin(self):
        from demo_app import create_demo_app

        with patch.dict(
            os.environ,
            {
                "CALLMED_DEMO_SANDBOX": "0",
                "SECRET_KEY": "sandbox-test-secret",
                "CORS_ORIGINS": "https://calmede.netlify.app",
                "MONGO_URI": "",
            },
            clear=False,
        ):
            with self.assertRaisesRegex(RuntimeError, "CALLMED_DEMO_SANDBOX"):
                create_demo_app()

        with patch.dict(
            os.environ,
            {
                "CALLMED_DEMO_SANDBOX": "1",
                "SECRET_KEY": "sandbox-test-secret",
                "CORS_ORIGINS": "https://calmede.netlify.app",
                "MONGO_URI": "",
            },
            clear=False,
        ):
            with patch("app.MongoRepository") as mongo_repository:
                demo_app = create_demo_app()

        mongo_repository.assert_not_called()
        response = demo_app.test_client().options(
            "/api/login",
            headers={
                "Origin": "https://calmede.netlify.app",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        self.assertEqual(
            response.headers.get("Access-Control-Allow-Origin"),
            "https://calmede.netlify.app",
        )
        login = demo_app.test_client().post(
            "/api/demo-login/patient",
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.get_json()["usuario"]["email"], "sabrina@AgendaMed.com")
        self.assertEqual(
            demo_app.test_client().post("/api/demo-login/unknown").status_code,
            404,
        )

        with patch.dict(
            os.environ,
            {
                "CALLMED_DEMO_SANDBOX": "1",
                "SECRET_KEY": "sandbox-test-secret",
                "CORS_ORIGINS": "https://calmede.netlify.app",
                "MONGO_URI": "mongodb://production-database.example",
            },
            clear=False,
        ):
            with self.assertRaisesRegex(RuntimeError, "não pode usar MongoDB"):
                create_demo_app()

    def test_public_api_does_not_expose_demo_login_route(self):
        response = self.client.post("/api/demo-login/admin")
        self.assertEqual(response.status_code, 404)

    def test_main_api_demo_login_is_opt_in_and_authenticates_all_example_profiles(self):
        with patch.dict(os.environ, {"DEMO_LOGIN_ENABLED": "true"}, clear=False):
            app = create_app(
                repository=InMemoryRepository(),
                config_overrides={
                    "SECRET_KEY": "test-secret-key-for-callmed",
                    "CORS_ORIGINS": ["https://calmede.netlify.app"],
                },
            )

        client = app.test_client()
        expected = {
            "admin": ("admin@AgendaMed.com", "Helena"),
            "doctor": ("altemar@clinica.com", "Dr. Altemar"),
            "patient": ("sabrina@AgendaMed.com", "Sabrina"),
        }
        for role, (email, name) in expected.items():
            with self.subTest(role=role):
                response = client.post(f"/api/demo-login/{role}")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json()["usuario"]["email"], email)
                self.assertEqual(response.get_json()["usuario"]["nome"], name)
                self.assertTrue(response.get_json()["token"])

        self.assertEqual(client.post("/api/demo-login/unknown").status_code, 404)

    def test_login_success(self):
        resp = self.client.post('/api/login', json={
            'email': 'admin@AgendaMed.com',
            'senha': '123456'
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()['usuario']['email'], 'admin@AgendaMed.com')
        self.assertEqual(resp.get_json()['usuario']['nome'], 'Helena')
        self.assertTrue(resp.get_json()["token"])
        self.assertNotIn("senha", resp.get_json()["usuario"])
        stored_user = self.repository.get_by_id("usuarios", 1)
        self.assertTrue(check_password_hash(stored_user["senha"], "123456"))
        self.assertEqual(resp.get_json()["usuario"]["tipo"], "admin")
        self.assertEqual(resp.get_json()["usuario"]["papel"], "admin")
        profile = self.client.get("/api/perfil/1")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.get_json()["tipo"], "admin")
        self.assertEqual(profile.get_json()["papel"], "admin")

    def test_authenticated_profile_uses_token_and_resolves_doctor_link(self):
        doctor = self.client.post(
            "/api/cadastro",
            json={
                "nome": "Profissional vinculado",
                "email": f"profissional-{uuid4().hex}@clinica.test",
                "senha": "senha-segura",
                "tipo": "clinica",
                "tipoClinica": "medico",
                "especialidade": "Cardiologia",
                "crm": "123456-SP",
            },
        )
        self.assertEqual(doctor.status_code, 201)
        doctor_email = doctor.get_json()["usuario"]["email"]
        doctor_login = self.client.post(
            "/api/login",
            json={"email": doctor_email, "senha": "senha-segura"},
        )
        self.assertEqual(doctor_login.status_code, 200)
        login_user = doctor_login.get_json()["usuario"]
        doctor_headers = {
            "Authorization": f"Bearer {doctor_login.get_json()['token']}"
        }

        current = self.client.get("/api/auth/me", headers=doctor_headers)
        self.assertEqual(current.status_code, 200)
        profile = current.get_json()
        self.assertEqual(login_user["papel"], "medico")
        self.assertEqual(profile["papel"], "medico")
        self.assertEqual(profile["id"], login_user["id"])
        self.assertEqual(profile["medicoId"], 5)
        self.assertEqual(profile["statusProfissional"], "pendente_validacao")
        self.assertEqual(profile["especialidade"], "Cardiologia")
        appointment_date = (date.today() + timedelta(days=30)).isoformat()
        self.repository.collections["agendamentos"].extend(
            [
                {
                    "id": 901,
                    "pacienteId": 3,
                    "medicoId": 5,
                    "data": appointment_date,
                    "hora": "10:00",
                    "status": "confirmado",
                },
                {
                    "id": 902,
                    "pacienteId": 3,
                    "medicoId": 2,
                    "data": appointment_date,
                    "hora": "11:00",
                    "status": "confirmado",
                },
            ]
        )
        calendar = self.client.get(
            "/api/agenda/calendario"
            f"?dataInicial={appointment_date}&dataFinal={appointment_date}",
            headers=doctor_headers,
        )
        self.assertEqual(calendar.status_code, 200)
        self.assertEqual(
            [event["id"] for event in calendar.get_json()["eventos"]],
            [901],
        )
        self.assertEqual(
            self.client.get(
                f"/api/perfil/{login_user['id']}", headers=doctor_headers
            ).get_json(),
            profile,
        )
        self.assertEqual(
            self.client.get(
                "/api/administradores", headers=doctor_headers
            ).status_code,
            403,
        )

    def test_authenticated_profile_does_not_merge_an_unrelated_patient_by_id(self):
        self.repository.collections["pacientes"].append(
            {
                "id": 2,
                "usuarioId": 999,
                "nome": "Registro de outra pessoa",
                "email": "outra-pessoa@example.test",
                "telefone": "dados-privados",
                "dataNascimento": "1980-01-01",
            }
        )
        doctor_login = self.client.post(
            "/api/login",
            json={"email": "altemar@clinica.com", "senha": "123456"},
        )
        headers = {
            "Authorization": f"Bearer {doctor_login.get_json()['token']}"
        }
        profile = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.get_json()["papel"], "medico")
        self.assertEqual(profile.get_json()["medicoId"], 2)
        self.assertNotIn("dataNascimento", profile.get_json())
        self.assertNotEqual(profile.get_json().get("telefone"), "dados-privados")

    def test_authenticated_profile_requires_a_valid_token(self):
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/api/auth/me").status_code, 401)

    def test_profile_ownership_never_falls_back_to_a_matching_collection_id(self):
        from services.helpers import owns_profile

        account = {"id": 12, "email": "account@example.test"}
        unrelated_profile = {
            "id": 12,
            "email": "another@example.test",
        }
        unlinked_profile = {"id": 12}
        self.assertFalse(owns_profile(unrelated_profile, account))
        self.assertFalse(owns_profile(unlinked_profile, account))
        self.assertTrue(
            owns_profile(
                {"id": 98, "email": "ACCOUNT@example.test"}, account
            )
        )

    def test_role_normalization_handles_casing_and_accents_without_guessing(self):
        from services.authorization import is_admin, user_role

        self.assertEqual(user_role({"tipo": "MÉDICO"}), "medico")
        self.assertEqual(
            user_role({"tipo": "CLINICA", "tipoClinica": "Médico"}),
            "medico",
        )
        self.assertTrue(is_admin({"tipoClinica": "ADMIN"}))
        self.assertIsNone(user_role({"tipo": "perfil-desconhecido"}))

    def test_admin_identity_is_canonical_and_cannot_be_assigned_by_a_user(self):
        patient_client = self.app.test_client()
        login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}

        self.assertEqual(
            patient_client.put(
                "/api/usuarios/3",
                json={"tipo": "admin"},
                headers=headers,
            ).status_code,
            400,
        )
        self.assertEqual(
            patient_client.put(
                "/api/perfil/3",
                json={"tipo": "admin", "tipoClinica": "admin"},
                headers=headers,
            ).status_code,
            400,
        )
        self.assertEqual(
            self.repository.get_by_id("usuarios", 3)["tipo"],
            "paciente",
        )
        self.assertEqual(
            self.app.test_client().get("/api/administradores").status_code,
            401,
        )

    def test_admin_creation_uses_canonical_primary_role(self):
        response = self.client.post(
            "/api/administradores",
            json={
                "nome": "Administrador novo",
                "email": f"admin-{uuid4().hex}@example.com",
                "senha": "senha-segura",
            },
        )
        self.assertEqual(response.status_code, 201)
        admin = response.get_json()["administrador"]
        self.assertEqual(admin["tipo"], "admin")
        self.assertEqual(admin["tipoClinica"], "admin")

    def test_login_rejects_wrong_password_and_missing_account(self):
        wrong_password = self.client.post(
            "/api/login",
            json={"email": "admin@AgendaMed.com", "senha": "incorrect"},
        )
        missing_user = self.client.post(
            "/api/login",
            json={"email": "missing@example.com", "senha": "123456"},
        )
        self.assertEqual(wrong_password.status_code, 401)
        self.assertEqual(missing_user.status_code, 401)

    def test_protected_routes_reject_missing_and_invalid_tokens(self):
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/api/usuarios").status_code, 401)
        invalid = anonymous.get(
            "/api/usuarios",
            headers={"Authorization": "Bearer invalid-token"},
        )
        self.assertEqual(invalid.status_code, 401)

    def test_regular_user_cannot_access_admin_operations(self):
        created = self.client.post(
            "/api/cadastro",
            json={
                "nome": "Paciente comum",
                "email": f"paciente-{uuid4().hex}@example.com",
                "senha": "minha-senha",
                "tipo": "paciente",
            },
        )
        self.assertEqual(created.status_code, 201)
        email = created.get_json()["usuario"]["email"]
        patient_client = self.app.test_client()
        login = patient_client.post(
            "/api/login",
            json={"email": email, "senha": "minha-senha"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
        self.assertEqual(
            patient_client.get("/api/usuarios", headers=headers).status_code,
            403,
        )
        self.assertEqual(
            patient_client.get("/api/config", headers=headers).status_code,
            403,
        )
        self.assertEqual(
            patient_client.get("/api/administradores", headers=headers).status_code,
            403,
        )

    def test_public_registration_cannot_create_admins_and_invalid_json_is_400(self):
        registration = self.app.test_client().post(
            "/api/cadastro",
            json={
                "nome": "Tentativa admin",
                "email": f"admin-{uuid4().hex}@example.com",
                "senha": "minha-senha",
                "tipo": "admin",
            },
        )
        malformed = self.app.test_client().post(
            "/api/cadastro",
            data="[",
            content_type="application/json",
        )
        self.assertEqual(registration.status_code, 403)
        self.assertEqual(malformed.status_code, 400)

    def test_public_doctor_registration_creates_linked_profile_and_login(self):
        client = self.app.test_client()
        email = f"medico-{uuid4().hex}@clinica.test"
        appointment = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": 3,
                "medicoId": 4,
                "data": (date.today() + timedelta(days=30)).isoformat(),
                "hora": "09:00",
            },
        )
        self.assertEqual(appointment.status_code, 201)
        registration = client.post(
            "/api/cadastro",
            json={
                "nome": "Dra. Nova",
                "email": email,
                "senha": "senha-segura",
                "tipo": "clinica",
                "tipoClinica": "medico",
                "especialidade": "Cardiologia",
                "crm": "123456-SP",
            },
        )

        self.assertEqual(registration.status_code, 201)
        user = registration.get_json()["usuario"]
        doctor = self.repository.find_by_field("medicos", "usuarioId", user["id"])
        self.assertEqual(user["tipoClinica"], "medico")
        self.assertEqual(doctor["nome"], "Dra. Nova")
        self.assertEqual(doctor["especialidade"], "Cardiologia")
        self.assertEqual(doctor["status"], "pendente_validacao")
        self.assertFalse(doctor["crmValidado"])

        login = client.post(
            "/api/login",
            json={"email": email, "senha": "senha-segura"},
        )
        self.assertEqual(login.status_code, 200)
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
        self.assertEqual(
            client.put(
                f"/api/medicos/{doctor['id']}",
                json={"status": "ativo", "crm": "999999-SP"},
                headers=headers,
            ).status_code,
            403,
        )
        patient_client = self.app.test_client()
        patient_login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        patient_headers = {
            "Authorization": f"Bearer {patient_login.get_json()['token']}"
        }
        listed_before_review = patient_client.get(
            "/api/medicos", headers=patient_headers
        ).get_json()
        self.assertNotIn(doctor["id"], [item["id"] for item in listed_before_review])

        approved = self.client.put(
            f"/api/medicos/{doctor['id']}",
            json={"status": "ativo", "crmValidado": True},
        )
        self.assertEqual(approved.status_code, 200)
        self.assertTrue(approved.get_json()["crmValidado"])
        self.assertEqual(approved.get_json()["status"], "ativo")
        listed_after_review = patient_client.get(
            "/api/medicos", headers=patient_headers
        ).get_json()
        self.assertIn(doctor["id"], [item["id"] for item in listed_after_review])
        self.assertEqual(
            next(item for item in listed_after_review if item["id"] == doctor["id"])["crm"],
            "123456-SP",
        )
        self.assertEqual(
            client.get("/api/agendamentos", headers=headers).status_code, 200
        )
        self.assertEqual(
            client.get("/api/agendamentos", headers=headers).get_json(), []
        )
        self.assertEqual(
            client.get(
                f"/api/agendamentos/{appointment.get_json()['id']}",
                headers=headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            client.put(
                "/api/medicos/4",
                json={"especialidade": "Pediatria"},
                headers=headers,
            ).status_code,
            403,
        )

    def test_public_doctor_registration_requires_profile_fields_without_orphan_user(self):
        email = f"medico-{uuid4().hex}@example.com"
        response = self.app.test_client().post(
            "/api/cadastro",
            json={
                "nome": "Médico sem CRM",
                "email": email,
                "senha": "senha-segura",
                "tipo": "clinica",
                "tipoClinica": "medico",
                "especialidade": "Cardiologia",
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.repository.find_by_field("usuarios", "email", email))

    def test_get_medicos(self):
        resp = self.client.get('/api/medicos')
        self.assertEqual(resp.status_code, 200)
        self.assertIsInstance(resp.get_json(), list)

    def test_public_specialty_catalog_returns_only_active_catalog_entries(self):
        self.repository.collections["especialidades"].append(
            {"id": 99, "nome": "Especialidade inativa", "status": "inativo"}
        )
        response = self.app.test_client().get("/api/catalogo/especialidades")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            "Especialidade inativa",
            [item["nome"] for item in response.get_json()],
        )
        self.assertTrue(all(item["status"] == "ativo" for item in response.get_json()))

    def test_patient_and_doctor_update(self):
        patient = self.client.put(
            '/api/pacientes/3',
            json={'telefone': '(11) 90000-0000', 'id': 999},
        )
        self.assertEqual(patient.status_code, 200)
        self.assertEqual(patient.get_json()['id'], 3)
        self.assertEqual(patient.get_json()['telefone'], '(11) 90000-0000')

        doctor = self.client.put(
            '/api/medicos/2',
            json={'especialidade': 'Pediatria', 'id': 999},
        )
        self.assertEqual(doctor.status_code, 200)
        self.assertEqual(doctor.get_json()['id'], 2)
        self.assertEqual(doctor.get_json()['nome'], 'Dr. Altemar')
        self.assertEqual(doctor.get_json()['especialidade'], 'Pediatria')

    def test_patient_cannot_create_confirmed_appointment_via_payload(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        response = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": 3,
                "medicoId": 4,
                "data": future_date,
                "hora": "09:00",
                "status": "confirmada",
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.get_json()["status"],
            "pendente_confirmacao",
        )

    def test_appointment_pending_notifications_and_read_state(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        created = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": 3,
                "medicoId": 4,
                "data": future_date,
                "hora": "09:00",
                "clientRequestId": "notification-appointment-request",
            },
        )
        self.assertEqual(created.status_code, 201)
        appointment = created.get_json()
        self.assertEqual(
            appointment["status"],
            "pendente_confirmacao",
        )
        self.assertIn(
            "Aguarde",
            self.repository.get_all("notificacoes")[0]["mensagem"],
        )

        repeated = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": 3,
                "medicoId": 4,
                "data": future_date,
                "hora": "09:00",
                "clientRequestId": "notification-appointment-request",
            },
        )
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(
            len(self.repository.get_all("notificacoes")),
            2,
        )

        patient_client = self.app.test_client()
        login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
        notifications = patient_client.get(
            "/api/notificacoes",
            headers=headers,
        )
        self.assertEqual(notifications.status_code, 200)
        patient_notifications = notifications.get_json()
        self.assertTrue(patient_notifications)
        self.assertTrue(
            all(str(item["usuarioId"]) == "3" for item in patient_notifications)
        )
        unread = patient_client.get(
            "/api/notificacoes/nao-lidas",
            headers=headers,
        )
        self.assertGreater(unread.get_json()["nao_lidas"], 0)

        notification_id = patient_notifications[0]["id"]
        marked = patient_client.patch(
            f"/api/notificacoes/{notification_id}/lida",
            headers=headers,
        )
        self.assertEqual(marked.status_code, 200)
        self.assertTrue(marked.get_json()["lida"])
        marked_all = patient_client.put(
            "/api/notificacoes",
            headers=headers,
        )
        self.assertEqual(marked_all.status_code, 200)
        self.assertEqual(
            patient_client.get(
                "/api/notificacoes/nao-lidas",
                headers=headers,
            ).get_json()["nao_lidas"],
            0,
        )

        confirmed = self.client.put(
            f"/api/agendamentos/{appointment['id']}",
            json={"status": "confirmada"},
        )
        self.assertEqual(confirmed.status_code, 200)
        confirmation_notifications = [
            item
            for item in self.repository.get_all("notificacoes")
            if item["tipo"] == "confirmacao"
            and str(item["usuarioId"]) == "3"
        ]
        self.assertTrue(confirmation_notifications)
        self.assertIn(
            "foi confirmada",
            confirmation_notifications[-1]["mensagem"],
        )

        another_client = self.app.test_client()
        another_login = another_client.post(
            "/api/login",
            json={"email": "altemar@clinica.com", "senha": "123456"},
        )
        another_headers = {
            "Authorization": f"Bearer {another_login.get_json()['token']}"
        }
        cross_access = another_client.patch(
            f"/api/notificacoes/{notification_id}/lida",
            headers=another_headers,
        )
        self.assertEqual(cross_access.status_code, 403)

    def test_calendar_isolated_by_profile_and_supports_filters(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        self.repository.collections["agendamentos"].extend(
            [
                {
                    "id": 501,
                    "pacienteId": 3,
                    "medicoId": 2,
                    "clinicaId": 21,
                    "data": future_date,
                    "hora": "09:00",
                    "status": "confirmado",
                    "isDemo": True,
                    "dataOrigin": "demo",
                },
                {
                    "id": 502,
                    "pacienteId": 3,
                    "medicoId": 4,
                    "clinicaId": 22,
                    "data": future_date,
                    "hora": "10:00",
                    "status": "pendente_confirmacao",
                },
            ]
        )

        admin_calendar = self.client.get(
            f"/api/agenda/calendario?dataInicial={future_date}&dataFinal={future_date}"
            "&incluirDemonstracao=true"
        )
        self.assertEqual(admin_calendar.status_code, 200)
        ids = [item["id"] for item in admin_calendar.get_json()["eventos"]]
        self.assertIn(501, ids)
        self.assertIn(502, ids)

        filtered = self.client.get(
            f"/api/agenda/calendario?dataInicial={future_date}&dataFinal={future_date}"
            "&medicoId=4&status=pendente_confirmacao"
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(
            [item["id"] for item in filtered.get_json()["eventos"]],
            [502],
        )

        doctor_client = self.app.test_client()
        doctor_login = doctor_client.post(
            "/api/login",
            json={"email": "altemar@clinica.com", "senha": "123456"},
        )
        doctor_headers = {
            "Authorization": f"Bearer {doctor_login.get_json()['token']}"
        }
        doctor_calendar = doctor_client.get(
            f"/api/agenda/calendario?dataInicial={future_date}&dataFinal={future_date}",
            headers=doctor_headers,
        )
        self.assertEqual(doctor_calendar.status_code, 200)
        self.assertTrue(
            all(
                str(item["medicoId"]) == "2"
                for item in doctor_calendar.get_json()["eventos"]
            )
        )
        cross_access = doctor_client.get(
            f"/api/agenda/calendario?medicoId=4",
            headers=doctor_headers,
        )
        self.assertEqual(cross_access.status_code, 200)
        self.assertTrue(
            all(
                str(item["medicoId"]) == "2"
                for item in cross_access.get_json()["eventos"]
            )
        )

        patient_client = self.app.test_client()
        patient_login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        patient_headers = {
            "Authorization": f"Bearer {patient_login.get_json()['token']}"
        }
        patient_calendar = patient_client.get(
            "/api/agenda/calendario",
            headers=patient_headers,
        )
        self.assertEqual(patient_calendar.status_code, 200)
        self.assertTrue(
            all(
                str(item["pacienteId"]) == "3"
                for item in patient_calendar.get_json()["eventos"]
            )
        )

    def test_string_appointment_id_supports_read_and_update(self):
        """IDs de agendamento no Mongo podem ser strings, não apenas inteiros."""
        future_date = (date.today() + timedelta(days=1)).isoformat()
        self.repository.insert(
            "agendamentos",
            {
                "id": "demo-agd-route-test",
                "pacienteId": 3,
                "medicoId": 2,
                "data": future_date,
                "hora": "10:00",
                "status": "pendente_confirmacao",
                "modalidade": "PRESENCIAL",
            },
        )

        fetched = self.client.get("/api/agendamentos/demo-agd-route-test")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.get_json()["id"], "demo-agd-route-test")

        updated = self.client.put(
            "/api/agendamentos/demo-agd-route-test",
            json={"status": "confirmado"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["status"], "confirmado")

    def test_doctor_can_block_calendar_and_it_is_visible(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        doctor_client = self.app.test_client()
        login = doctor_client.post(
            "/api/login",
            json={"email": "altemar@clinica.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
        blocked = doctor_client.post(
            "/api/agenda/bloqueios",
            json={
                "data": future_date,
                "inicio": "12:00",
                "fim": "13:00",
                "motivo": "Intervalo",
            },
            headers=headers,
        )
        self.assertEqual(blocked.status_code, 201)

        calendar = doctor_client.get(
            f"/api/agenda/calendario?dataInicial={future_date}&dataFinal={future_date}",
            headers=headers,
        )
        self.assertEqual(calendar.status_code, 200)
        self.assertTrue(
            any(
                block["inicio"] == "12:00"
                and block["fim"] == "13:00"
                for block in calendar.get_json()["bloqueios"]
            )
        )

    def test_calendar_block_requests_are_idempotent_and_reject_overlaps(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        doctor_client = self.app.test_client()
        login = doctor_client.post(
            "/api/login",
            json={"email": "altemar@clinica.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
        payload = {
            "data": future_date,
            "inicio": "12:00",
            "fim": "13:00",
            "motivo": "Intervalo",
        }

        first = doctor_client.post(
            "/api/agenda/bloqueios", json=payload, headers=headers
        )
        repeated = doctor_client.post(
            "/api/agenda/bloqueios", json=payload, headers=headers
        )
        overlap = doctor_client.post(
            "/api/agenda/bloqueios",
            json={**payload, "inicio": "12:30", "fim": "13:30"},
            headers=headers,
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(repeated.status_code, 201)
        self.assertEqual(repeated.get_json()["bloqueio"], first.get_json()["bloqueio"])
        self.assertEqual(overlap.status_code, 409)
        saved_doctor = self.repository.get_by_id("medicos", 2)
        saved_blocks = saved_doctor["agenda"]["bloqueios"]
        matching_blocks = [
            item
            for item in saved_blocks
            if item.get("data") == future_date
            and item.get("inicio") == "12:00"
            and item.get("fim") == "13:00"
        ]
        self.assertEqual(len(matching_blocks), 1)
        matching_notifications = [
            item
            for item in self.repository.get_all("notificacoes")
            if item.get("idempotenciaChave")
            == f"agenda-block:2:{future_date}:12:00:13:00"
        ]
        self.assertEqual(len(matching_notifications), 1)

    def test_doctor_can_remove_only_their_own_calendar_block(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        doctor_client = self.app.test_client()
        doctor_login = doctor_client.post(
            "/api/login",
            json={"email": "altemar@clinica.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {doctor_login.get_json()['token']}"}
        created = doctor_client.post(
            "/api/agenda/bloqueios",
            json={"data": future_date, "inicio": "11:00", "fim": "11:30"},
            headers=headers,
        )
        self.assertEqual(created.status_code, 201)
        block_id = created.get_json()["bloqueio"]["id"]
        removed = doctor_client.delete(
            f"/api/agenda/bloqueios/{block_id}", headers=headers
        )
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(removed.get_json()["bloqueio"]["id"], block_id)

        calendar = doctor_client.get(
            f"/api/agenda/calendario?dataInicial={future_date}&dataFinal={future_date}",
            headers=headers,
        )
        self.assertFalse(
            any(str(block["id"]) == str(block_id) for block in calendar.get_json()["bloqueios"])
        )

        patient_client = self.app.test_client()
        patient_login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        patient_headers = {"Authorization": f"Bearer {patient_login.get_json()['token']}"}
        denied = patient_client.delete(
            f"/api/agenda/bloqueios/{block_id}", headers=patient_headers
        )
        self.assertEqual(denied.status_code, 403)

    def test_professional_patient_list_is_linked_paginated_and_minimal(self):
        self.repository.collections["pacientes"].append(
            {"id": 44, "nome": "Paciente de outro profissional", "email": "private@example.com", "telefone": "000"}
        )
        self.repository.collections["agendamentos"].append(
            {
                "id": 44,
                "pacienteId": 44,
                "medicoId": 4,
                "data": (date.today() + timedelta(days=10)).isoformat(),
                "hora": "09:00",
                "status": "confirmado",
            }
        )
        doctor_client = self.app.test_client()
        login = doctor_client.post(
            "/api/login",
            json={"email": "altemar@clinica.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
        response = doctor_client.get(
            "/api/profissional/pacientes?pagina=1&porPagina=1&busca=Sabrina",
            headers=headers,
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body["paginacao"]["total"], 1)
        self.assertEqual(body["pacientes"][0]["nome"], "Sabrina")
        self.assertEqual(body["pacientes"][0]["vinculo"], "atendimento")
        self.assertNotIn("email", body["pacientes"][0])
        self.assertNotIn("telefone", body["pacientes"][0])
        self.assertNotIn("data_nascimento", body["pacientes"][0])

        invalid_limit = doctor_client.get(
            "/api/profissional/pacientes?porPagina=51", headers=headers
        )
        self.assertEqual(invalid_limit.status_code, 400)
        patient_client = self.app.test_client()
        patient_login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        denied = patient_client.get(
            "/api/profissional/pacientes",
            headers={"Authorization": f"Bearer {patient_login.get_json()['token']}"},
        )
        self.assertEqual(denied.status_code, 403)

    def test_doctor_can_refuse_request_and_patient_is_notified(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        created_response = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": 3,
                "medicoId": 2,
                "data": future_date,
                "hora": "08:00",
            },
        )
        self.assertEqual(created_response.status_code, 201)
        created = created_response.get_json()
        doctor_client = self.app.test_client()
        login = doctor_client.post(
            "/api/login",
            json={"email": "altemar@clinica.com", "senha": "123456"},
        )
        response = doctor_client.put(
            f"/api/agendamentos/{created['id']}",
            json={"status": "recusado"},
            headers={"Authorization": f"Bearer {login.get_json()['token']}"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "recusado")
        notifications = self.repository.get_all("notificacoes")
        patient_notice = next(
            item for item in notifications
            if item.get("usuarioId") == 3 and item.get("tipo") == "recusa"
        )
        self.assertIn("Solicitação recusada", patient_notice["titulo"])

    def test_schedule_update_cannot_remove_an_active_appointment_slot(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        self.client.post(
            "/api/agendamentos",
            json={"pacienteId": 3, "medicoId": 2, "data": future_date, "hora": "08:00"},
        )
        doctor_client = self.app.test_client()
        login = doctor_client.post(
            "/api/login",
            json={"email": "altemar@clinica.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
        response = doctor_client.put(
            "/api/medicos/2",
            json={
                "agenda": {
                    "duracaoConsultaMinutos": 30,
                    "horariosSemana": {},
                }
            },
            headers=headers,
        )
        self.assertEqual(response.status_code, 409)
        saved = self.repository.get_by_id("medicos", 2)
        self.assertTrue(saved["agenda"]["horariosSemana"])

    def test_complete_appointment_crud_and_conflict_validation(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        created = self.client.post(
            '/api/agendamentos',
            json={
                'pacienteId': 3,
                'medicoId': 4,
                'data': future_date,
                'hora': '09:00',
                'observacoes': 'Consulta de acompanhamento',
            },
        )
        self.assertEqual(created.status_code, 201)
        appointment = created.get_json()
        appointment_id = appointment['id']
        self.assertEqual(appointment['pacienteNome'], 'Sabrina')
        self.assertEqual(appointment['medicoNome'], 'Dra. Ana Souza')
        self.assertEqual(appointment['status'], 'pendente_confirmacao')

        fetched = self.client.get(f'/api/agendamentos/{appointment_id}')
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.get_json()['id'], appointment_id)

        conflict = self.client.post(
            '/api/agenda',
            json={
                'pacienteId': 3,
                'medicoId': 4,
                'data': future_date,
                'hora': '09:00',
            },
        )
        self.assertEqual(conflict.status_code, 409)

        updated = self.client.put(
            f'/api/agendamentos/{appointment_id}',
            json={'status': 'confirmado'},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()['observacoes'], 'Consulta de acompanhamento')
        self.assertEqual(updated.get_json()['status'], 'confirmado')

        deleted = self.client.delete(f'/api/agendamentos/{appointment_id}')
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(
            self.client.get(f'/api/agendamentos/{appointment_id}').status_code,
            404,
        )

    def test_appointment_requires_existing_patient_doctor_and_slot(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        missing_fields = self.client.post('/api/agendamentos', json={})
        self.assertEqual(missing_fields.status_code, 400)

        missing_patient = self.client.post(
            '/api/agendamentos',
            json={
                'pacienteId': 999,
                'medicoId': 4,
                'data': future_date,
                'hora': '09:00',
            },
        )
        self.assertEqual(missing_patient.status_code, 404)

        missing_doctor = self.client.post(
            '/api/agendamentos',
            json={
                'pacienteId': 3,
                'medicoId': 999,
                'data': future_date,
                'hora': '09:00',
            },
        )
        self.assertEqual(missing_doctor.status_code, 404)

        invalid_slot = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": 3,
                "medicoId": 4,
                "data": future_date,
                "hora": "09:15",
            },
        )
        self.assertEqual(invalid_slot.status_code, 400)

        invalid_availability_slot = self.client.get(
            f"/api/medicos/4/disponibilidade?data={future_date}&hora=09:15"
        )
        self.assertEqual(invalid_availability_slot.status_code, 400)

    def test_admin_crud(self):
        admins = self.client.get('/api/administradores')
        self.assertEqual(admins.status_code, 200)
        self.assertEqual([item['id'] for item in admins.get_json()], [1])
        self.assertNotIn('senha', admins.get_json()[0])

        created = self.client.post(
            '/api/administradores',
            json={
                'nome': 'Admin novo',
                'email': f'admin-{uuid4().hex}@example.com',
                'senha': 'senha-segura',
            },
        )
        self.assertEqual(created.status_code, 201)
        admin = created.get_json()['administrador']
        self.assertEqual(admin['tipoClinica'], 'admin')
        self.assertNotIn('senha', admin)

        updated = self.client.put(
            f"/api/administradores/{admin['id']}",
            json={'nome': 'Admin atualizado'},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()['nome'], 'Admin atualizado')

        fetched = self.client.get(f"/api/administradores/{admin['id']}")
        self.assertEqual(fetched.status_code, 200)
        self.assertNotIn('senha', fetched.get_json())

        deleted = self.client.delete(f"/api/administradores/{admin['id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(
            self.client.get(f"/api/administradores/{admin['id']}").status_code,
            404,
        )

    def test_matchmaking(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        resp = self.client.post('/api/matchmaking', json={
            'modo': 'busca_tradicional',
            'paciente_id': 3,
            'especialidade': 'Cardiologia',
            'data': future_date,
            'hora': '14:00'
        })
        self.assertEqual(resp.status_code, 200)
        self.assertIn('recomendacoes', resp.get_json())
        self.assertGreater(len(resp.get_json()['recomendacoes']), 0)
        self.assertEqual(resp.get_json()['recomendacoes'][0]['especialidade'], 'Cardiologia')
        self.assertEqual(resp.get_json()['recomendacoes'][0]['prioridade'], 'especialidade_e_disponibilidade')

    def test_matchmaking_returns_only_optional_profile_details_from_catalog_data(self):
        doctor = self.repository.collections["medicos"][1]
        self.repository.collections["clinicas"].append(
            {
                "id": 21,
                "nome": "Clínica Centro",
                "status": "ativo",
                "cidade": "São Paulo",
            }
        )
        doctor.update(
            {
                "fotoUrl": "https://example.test/doctor.png",
                "clinicaNome": "Clínica Centro",
                "clinicaId": 21,
                "localizacao": "São Paulo",
                "modalidade": "presencial",
                "formacao": ["Residência cadastrada"],
                "experiencia": "Experiência informada no perfil",
            }
        )

        response = self.client.post(
            "/api/matchmaking",
            json={"modo": "busca_tradicional", "paciente_id": 3, "especialidade": "Cardiologia"},
        )

        self.assertEqual(response.status_code, 200)
        recommendation = next(
            item
            for item in response.get_json()["recomendacoes"]
            if item["id"] == 4
        )
        self.assertEqual(recommendation["fotoUrl"], doctor["fotoUrl"])
        self.assertEqual(
            recommendation["clinicas"][0]["id"],
            21,
        )
        self.assertEqual(recommendation["clinicas"][0]["nome"], "Clínica Centro")
        self.assertEqual(recommendation["clinicas"][0]["cidade"], "São Paulo")
        self.assertEqual(recommendation["formacao"], doctor["formacao"])
        self.assertNotIn("biografia", recommendation)

    def test_matchmaking_validates_filters_and_paginates_catalog_results(self):
        self.repository.collections["clinicas"].extend(
            [
                {
                    "id": 21,
                    "nome": "Clínica Centro",
                    "status": "ativo",
                    "cidade": "São Paulo",
                },
                {
                    "id": 22,
                    "nome": "Clínica Inativa",
                    "status": "inativo",
                    "cidade": "São Paulo",
                },
            ]
        )
        for doctor in self.repository.collections["medicos"]:
            doctor.update(
                {
                    "especialidade": "Cardiologia",
                    "clinicaId": 21,
                    "clinicaNome": "Clínica Centro",
                    "cidade": "São Paulo",
                }
            )
        ana = self.repository.get_by_id("medicos", 4)
        ana["modalidade"] = ["presencial", "online"]
        self.repository.replace("medicos", ana)
        altemar = self.repository.get_by_id("medicos", 2)
        altemar["modalidade"] = "online"
        self.repository.replace("medicos", altemar)

        filtered = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": 3,
                "clinicaId": 21,
                "modalidade": "Presencial",
                "localizacao": "São Paulo",
                "porPagina": 1,
                "ordenacao": "nome",
            },
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(
            [item["id"] for item in filtered.get_json()["recomendacoes"]],
            [4],
        )
        self.assertEqual(filtered.get_json()["filtros"]["especialidade"], "Cardiologia")

        online = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": 3,
                "clinicaId": 21,
                "modalidade": "online",
            },
        )
        self.assertEqual(online.status_code, 200)
        self.assertEqual(
            [item["id"] for item in online.get_json()["recomendacoes"]],
            [2, 4],
        )

        first_page = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
                "clinicaId": 21,
                "porPagina": 1,
                "ordenacao": "nome",
            },
        ).get_json()
        second_page = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
                "clinicaId": 21,
                "pagina": 2,
                "porPagina": 1,
                "ordenacao": "nome",
            },
        ).get_json()
        self.assertEqual([item["id"] for item in first_page["recomendacoes"]], [2])
        self.assertEqual([item["id"] for item in second_page["recomendacoes"]], [4])
        self.assertEqual(first_page["paginacao"]["total"], 2)
        self.assertEqual(second_page["paginacao"]["total_paginas"], 2)

        unlinked = {
            "id": 5,
            "nome": "Profissional sem vínculo de clínica",
            "especialidade": "Cardiologia",
            "clinicaNome": "Clínica Centro",
            "status": "ativo",
        }
        self.repository.collections["medicos"].append(unlinked)
        linked_clinic = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "clinicaId": 21,
            },
        )
        self.assertEqual(linked_clinic.status_code, 200)
        self.assertEqual(
            [item["id"] for item in linked_clinic.get_json()["recomendacoes"]],
            [2, 4],
        )

        inactive_clinic = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "clinicaId": 22,
            },
        )
        self.assertEqual(inactive_clinic.status_code, 404)

    def test_matchmaking_matches_accented_general_practice_specialty(self):
        response = self.client.post(
            "/api/matchmaking",
            json={"modo": "busca_tradicional", "paciente_id": 3, "especialidade": "Clinica Geral"},
        )

        self.assertEqual(response.status_code, 200)
        recommendations = response.get_json()["recomendacoes"]
        self.assertEqual([2], [item["id"] for item in recommendations])

    def test_matchmaking_respects_declared_gender_and_real_coordinates(self):
        doctor = self.repository.get_by_id("medicos", 4)
        doctor["generoProfissional"] = "feminino"
        doctor["latitude"] = -8.118
        doctor["longitude"] = -34.891
        self.repository.replace("medicos", doctor)
        male = {
            "id": 77,
            "nome": "Profissional 77",
            "especialidade": "Cardiologia",
            "generoProfissional": "masculino",
            "latitude": -8.200,
            "longitude": -34.950,
            "status": "ativo",
        }
        unknown = {
            "id": 78,
            "nome": "Dra. Perfil sem declaração",
            "especialidade": "Cardiologia",
            "latitude": -8.200,
            "longitude": -34.950,
            "status": "ativo",
        }
        self.repository.collections["medicos"].extend([male, unknown])

        mandatory = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
                "generoProfissional": "feminino",
                "generoObrigatorio": True,
            },
        )
        self.assertEqual(mandatory.status_code, 200)
        self.assertEqual(
            [item["id"] for item in mandatory.get_json()["recomendacoes"]],
            [4],
        )

        flexible = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
                "generoProfissional": " FEMININO ",
                "generoObrigatorio": False,
                "latitude": -8.120,
                "longitude": -34.890,
                "raioKm": 50,
            },
        )
        self.assertEqual(flexible.status_code, 200)
        ids = [item["id"] for item in flexible.get_json()["recomendacoes"]]
        self.assertIn(4, ids)
        self.assertNotIn(77, ids)
        self.assertNotIn(78, ids)
        self.assertEqual(ids, [4])
        first = next(
            item
            for item in flexible.get_json()["recomendacoes"]
            if item["id"] == 4
        )
        self.assertIn("distanciaKm", first)
        self.assertEqual(first["distanciaTipo"], "linha_reta")

        unknown_gender = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
                "generoProfissional": "indefinido",
            },
        )
        self.assertEqual(unknown_gender.status_code, 400)

        no_preference = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
            },
        )
        self.assertEqual(no_preference.status_code, 200)
        self.assertEqual(
            {item["id"] for item in no_preference.get_json()["recomendacoes"]},
            {4, 77, 78},
        )

        altemar_gender_filter = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Clínica Geral",
                "generoProfissional": "feminino",
                "generoObrigatorio": False,
            },
        )
        self.assertEqual(altemar_gender_filter.status_code, 200)
        self.assertEqual(
            altemar_gender_filter.get_json()["recomendacoes"],
            [],
        )

        no_coordinates = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
                "raioKm": 10,
            },
        )
        self.assertEqual(no_coordinates.status_code, 200)
        self.assertEqual(no_coordinates.get_json()["recomendacoes"], [])

    def test_matchmaking_filters_by_provider_service_neighborhood(self):
        self.repository.collections["medicos"].append(
            {
                "id": 78,
                "nome": "Cardiologista em Boa Viagem",
                "especialidade": "Cardiologia",
                "status": "ativo",
                "bairro": "Boa Viagem",
                "modalidade": ["online"],
            }
        )
        response = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
                "bairro": "Boa Viagem",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.get_json()["recomendacoes"]],
            [78],
        )

    def test_natural_no_gender_preference_can_finish_optional_question(self):
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        conversation["estado"] = "collecting_preferences"
        conversation["status"] = "collecting_preferences"
        conversation["aguardando"] = "genero_profissional_match"
        conversation["preferencias"].update(
            {
                "periodo": "manha",
                "modalidade": "online",
                "bairro": "Boa Viagem",
            }
        )
        conversation["preferencias_metadados"] = {
            "data_desejada": {
                "respondida": True,
                "origem": "resposta_direta",
                "confirmada": True,
            }
        }
        repository.replace("triagens", conversation)

        updated = service.send_message(
            conversation["id"], "Não tenho preferência de gênero", actor
        )

        self.assertEqual(updated["estado"], "pending_matchmaking")
        self.assertIsNone(updated["preferencias"]["genero_profissional"])
        self.assertFalse(updated["preferencias"]["genero_obrigatorio"])
        self.assertTrue(
            updated["preferencias_metadados"]["genero_profissional"]["respondida"]
        )

    def test_triage_gender_preference_explains_strict_filter(self):
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        conversation["estado"] = "collecting_preferences"
        conversation["status"] = "collecting_preferences"
        conversation["aguardando"] = "genero_profissional_match"
        conversation["preferencias"].update(
            {
                "periodo": "manha",
                "modalidade": "online",
                "bairro": "Boa Viagem",
            }
        )
        repository.replace("triagens", conversation)

        updated = service.send_message(
            conversation["id"], "Prefiro uma médica", actor
        )

        self.assertEqual(updated["preferencias"]["genero_profissional"], "feminino")
        self.assertTrue(
            any(
                "filtro por profissionais" in message["conteudo"].casefold()
                for message in updated["mensagens"]
                if message.get("papel") == "assistant"
            )
        )

    def test_conversational_intent_updates_preferences_without_presuming_gender(self):
        client = self.app.test_client()
        login = client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
        created = client.post(
            "/api/triagem/conversas",
            json={},
            headers=headers,
        )
        conversation_id = created.get_json()["id"]

        first = client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "Prefiro atendimento online"},
            headers=headers,
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.get_json()["preferencias"]["modalidade"], "online")

        gender = client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "Prefiro uma médica"},
            headers=headers,
        )
        self.assertEqual(gender.status_code, 200)
        preferences = gender.get_json()["preferencias"]
        self.assertEqual(preferences["genero_profissional"], "feminino")
        self.assertFalse(preferences["genero_obrigatorio"])

    def test_structured_ai_preferences_are_reviewed_and_passed_to_matchmaking(self):
        class PreferenceProvider:
            name = "synthetic-test"
            model = "fixture"

            def interpret(self, message, _context=None):
                updates = []
                if message.casefold().startswith("sim,"):
                    updates = [
                        {
                            "field": "modalidade",
                            "value": "online",
                            "evidence": "online",
                            "mandatory": False,
                            "explicit": True,
                        },
                        {
                            "field": "periodo",
                            "value": "manha",
                            "evidence": "de manhã",
                            "mandatory": False,
                            "explicit": True,
                        },
                        {
                            "field": "localizacao",
                            "value": "Boa Viagem",
                            "evidence": "Boa Viagem",
                            "mandatory": False,
                            "explicit": True,
                        },
                        {
                            "field": "genero_profissional",
                            "value": "feminino",
                            "evidence": "uma médica",
                            "mandatory": False,
                            "explicit": True,
                        },
                    ]
                return CallMedAIProviderTests.valid_interpretation(
                    assistant_response="Entendi as preferências que você informou.",
                    preference_updates=updates,
                )

        repository = InMemoryRepository()
        provider = PreferenceProvider()
        service = TriageService(repository, ai_provider=provider)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        conversation["dados"].update(
            {
                "queixa_principal": "acompanhamento do coração",
                "categorias": ["cardiovascular"],
                "verificacao_seguranca": "sem_sinal_grave_relatado",
            }
        )
        conversation["estado"] = "triage_summary"
        conversation["status"] = "triage_summary"
        conversation["resumo"] = service._build_summary(conversation)
        service._ask(
            conversation,
            "confirmar_resumo",
            conversation["resumo"] + "\n\nEste resumo está correto?",
            state="triage_summary",
        )
        repository.replace("triagens", conversation)

        confirmed = service.send_message(
            conversation["id"],
            "Sim, prefiro atendimento online de manhã, perto de Boa Viagem e uma médica.",
            actor,
        )
        self.assertEqual(confirmed["aguardando"], "data_desejada")
        self.assertEqual(confirmed["preferencias"]["modalidade"], "online")
        self.assertEqual(confirmed["preferencias"]["periodo"], "manha")
        self.assertEqual(confirmed["preferencias"]["bairro"], "Boa Viagem")
        self.assertEqual(
            confirmed["preferencias"]["genero_profissional"], "feminino"
        )
        self.assertIsNone(confirmed["preferencias"]["latitude"])
        self.assertIsNone(confirmed["preferencias"]["longitude"])
        self.assertFalse(
            confirmed["preferencias_metadados"]["bairro"]["confirmada"]
        )
        self.assertIn("Boa Viagem", confirmed["mensagens"][-2]["conteudo"])

        date_answer = service.send_message(
            conversation["id"],
            "sem preferência",
            actor,
        )
        self.assertEqual(date_answer["estado"], "pending_matchmaking")
        self.assertEqual(
            date_answer["matchmaking"]["entrada"]["preferencias"]["bairro"],
            "Boa Viagem",
        )
        self.assertEqual(
            date_answer["matchmaking"]["entrada"]["preferencias"][
                "genero_profissional"
            ],
            "feminino",
        )

        repository.collections["medicos"].append(
            {
                "id": 88,
                "nome": "Profissional cadastrado em Boa Viagem",
                "especialidade": "Cardiologia",
                "especialidades": ["Cardiologia"],
                "status": "ativo",
                "bairro": "Boa Viagem",
                "modalidade": ["online"],
                "generoProfissional": "feminino",
            }
        )
        matching_app = create_app(
            repository=repository,
            config_overrides={"SECRET_KEY": "test-secret-key-for-callmed"},
        )
        matching_client = matching_app.test_client()
        admin_login = matching_client.post(
            "/api/login",
            json={"email": "admin@AgendaMed.com", "senha": "123456"},
        )
        matching = matching_client.post(
            "/api/matchmaking",
            json={
                "modo": "pre_triagem",
                "triagemId": conversation["id"],
                "especialidade": "Cardiologia",
            },
            headers={
                "Authorization": f"Bearer {admin_login.get_json()['token']}"
            },
        )
        self.assertEqual(matching.status_code, 200)
        self.assertEqual(
            [item["id"] for item in matching.get_json()["recomendacoes"]],
            [88],
        )

    def test_matchmaking_name_search_is_partial_case_and_accent_insensitive(self):
        response = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "medico": "  ÁNA   souzá ",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.get_json()["recomendacoes"]],
            [4],
        )

    def test_matchmaking_shows_specialty_without_fictitious_availability(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        doctor = self.repository.get_by_id("medicos", 4)
        doctor.pop("agenda", None)
        self.repository.replace("medicos", doctor)

        response = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
                "data": future_date,
                "periodo": "manha",
            },
        )
        self.assertEqual(response.status_code, 200)
        doctor_result = next(
            item
            for item in response.get_json()["recomendacoes"]
            if item["id"] == 4
        )
        self.assertFalse(doctor_result["disponibilidade"]["disponivel"])
        self.assertFalse(doctor_result["disponibilidade"]["verificada"])
        self.assertEqual(doctor_result["secao_recomendacao"], "outras_opcoes")
        self.assertIn(
            "disponibilidade em data específica",
            doctor_result["compatibilidade"]["criterios_nao_verificados"],
        )

    def test_matchmaking_ranking_is_deterministic_and_period_is_real_availability(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        doctor = self.repository.get_by_id("medicos", 4)
        doctor["formacao"] = ["Residência"]
        doctor["experiencia"] = "Atendimento ambulatorial"
        doctor["modalidade"] = ["presencial", "online"]
        self.repository.replace("medicos", doctor)

        response = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
                "modalidade": "presencial",
                "periodo": "manha",
                "data": future_date,
            },
        )
        self.assertEqual(response.status_code, 200)
        recommendation = next(
            item
            for item in response.get_json()["recomendacoes"]
            if item["id"] == 4
        )
        compatibility = recommendation["compatibilidade"]
        self.assertIn("pontuacao", compatibility)
        self.assertIn("criterios", compatibility)
        self.assertTrue(
            any("especialidade" in text.lower() for text in compatibility["criterios"])
        )
        self.assertEqual(
            response.get_json()["recomendacoes"],
            self.client.post(
                "/api/matchmaking",
                json={
                    "modo": "busca_tradicional",
                    "pacienteId": 3,
                    "especialidade": "Cardiologia",
                    "modalidade": "presencial",
                    "periodo": "manha",
                    "data": future_date,
                },
            ).get_json()["recomendacoes"],
        )
        self.assertIn(
            recommendation["secao_recomendacao"],
            {"melhor_compatibilidade", "outras_opcoes"},
        )

    def test_matchmaking_lists_duplicate_demo_profiles_once(self):
        self.repository.collections["medicos"].extend(
            [
                {
                    "id": 90,
                    "nome": "Dra. Ana Exemplo",
                    "especialidade": "Cardiologia",
                    "crm": "DEMO-CRM-001",
                    "status": "ativo",
                },
                {
                    "id": 91,
                    "nome": "Dra. Ana Exemplo",
                    "especialidade": "Cardiologia",
                    "crm": "demo-crm-001",
                    "status": "ativo",
                },
            ]
        )

        response = self.client.post(
            "/api/matchmaking",
            json={"modo": "busca_tradicional", "paciente_id": 3, "especialidade": "Cardiologia"},
        )

        recommendations = response.get_json()["recomendacoes"]
        demo_records = [
            item
            for item in recommendations
            if (item.get("crm") or "").casefold() == "demo-crm-001"
        ]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(demo_records, [])

    def test_doctor_directory_lists_duplicate_demo_profiles_once(self):
        self.repository.collections["medicos"].extend(
            [
                {
                    "id": 90,
                    "nome": "Dra. Ana Exemplo",
                    "especialidade": "Cardiologia",
                    "crm": "DEMO-CRM-001",
                    "status": "ativo",
                },
                {
                    "id": 91,
                    "nome": "Dra. Ana Exemplo",
                    "especialidade": "Cardiologia",
                    "crm": "demo-crm-001",
                    "status": "ativo",
                },
            ]
        )

        patient_client = self.app.test_client()
        login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        response = patient_client.get(
            "/api/medicos",
            headers={"Authorization": f"Bearer {login.get_json()['token']}"},
        )

        demo_records = [
            item
            for item in response.get_json()
            if item.get("crm", "").casefold() == "demo-crm-001"
        ]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(demo_records, [])

    def test_matchmaking_accepts_frontend_fields_and_checks_availability(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        resp = self.client.post('/api/matchmaking', json={
            'modo': 'busca_tradicional',
            'pacienteId': '3',
            'especialidade': 'Cardiologia',
            'data': future_date,
            'hora': '14:00'
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()['recomendacoes'][0]['id'], 4)

        availability_date = (date.today() + timedelta(days=30)).isoformat()
        disponibilidade = self.client.get(
            f'/api/medicos/2/disponibilidade?data={availability_date}'
        )
        self.assertEqual(disponibilidade.status_code, 200)
        self.assertTrue(
            next(
                item
                for item in disponibilidade.get_json()['horarios']
                if item['hora'] == '14:00'
            )['disponivel']
        )

    def test_matchmaking_does_not_invent_specialties_or_compatibility_scores(self):
        response = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "paciente_id": 3,
                "especialidade": "Especialidade Inventada",
            },
        )

        self.assertEqual(response.status_code, 404)

        routine = self.client.post(
            "/api/matchmaking",
            json={"modo": "busca_tradicional", "paciente_id": 3, "especialidade": "Clinica Geral"},
        ).get_json()
        recommendation = routine["recomendacoes"][0]
        self.assertNotIn("score", recommendation)
        self.assertIsNone(recommendation["disponivel"])
        self.assertFalse(recommendation["disponibilidade"]["verificada"])

    def test_visual_triage_suggests_only_catalogued_related_specialties(self):
        triage = self.create_pending_triage("minha vista ta embassada")
        response = self.client.post(
            "/api/matchmaking",
            json={"modo": "pre_triagem", "triagemId": triage["id"]},
        )

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        suggestions = result["triagem"]["especialidades_sugeridas"]
        self.assertEqual(suggestions, ["Oftalmologia"])
        self.assertEqual(result["recomendacoes"], [])
        self.assertEqual(
            result["triagem"]["estado_validacao_clinica"],
            "requer_revisao_profissional",
        )

        selected = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "pre_triagem",
                "triagemId": triage["id"],
                "especialidade": "Oftalmologia",
            },
        )
        self.assertEqual(selected.status_code, 200)
        self.assertEqual(selected.get_json()["recomendacoes"], [])

    def test_triage_specialty_selection_accepts_catalog_id_and_excludes_mismatches(self):
        triage = self.create_pending_triage("meu joelho ta dueno")
        self.repository.collections["medicos"].append(
            {
                "id": 77,
                "nome": "Especialista Ortopedista",
                "especialidade": "Ortopedia",
                "status": "ativo",
            }
        )
        initial = self.client.post(
            "/api/matchmaking",
            json={"modo": "pre_triagem", "triagemId": triage["id"]},
        )
        self.assertEqual(initial.status_code, 200)
        specialty_options = initial.get_json()["triagem"]["especialidades_sugeridas_com_id"]
        orthopedic = next(
            item for item in specialty_options if item["nome"] == "Ortopedia"
        )
        selected = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "pre_triagem",
                "triagemId": triage["id"],
                "especialidade": orthopedic["id"],
            },
        )
        self.assertEqual(selected.status_code, 200)
        recommendations = selected.get_json()["recomendacoes"]
        self.assertTrue(recommendations)
        self.assertTrue(
            all(
                "Ortopedia" in item["especialidades"]
                for item in recommendations
            )
        )

    def test_knee_triage_matches_only_selected_orthopedic_professionals(self):
        triage = self.create_pending_triage("meu joelho ta dueno")
        doctor = {
            "id": 5,
            "nome": "Profissional de teste ortopedia",
            "especialidade": "Ortopedia",
            "status": "ativo",
        }
        self.repository.collections["medicos"].append(doctor)
        suggestions = self.client.post(
            "/api/matchmaking",
            json={"modo": "pre_triagem", "triagemId": triage["id"]},
        ).get_json()["triagem"]["especialidades_sugeridas"]
        self.assertIn("Ortopedia", suggestions)

        selected = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "pre_triagem",
                "triagemId": triage["id"],
                "especialidade": "Ortopedia",
            },
        )
        self.assertEqual(selected.status_code, 200)
        self.assertEqual(
            [item["id"] for item in selected.get_json()["recomendacoes"]],
            [5],
        )
        self.assertEqual(
            selected.get_json()["recomendacoes"][0]["especialidade"],
            "Ortopedia",
        )

    def test_multi_specialty_doctor_is_deduplicated_by_persisted_id(self):
        doctor = {
            "id": 5,
            "nome": "Profissional com duas especialidades",
            "especialidade": "Cardiologia",
            "especialidades": ["Ortopedia"],
            "status": "ativo",
        }
        self.repository.collections["medicos"].extend(
            [deepcopy(doctor), deepcopy(doctor)]
        )

        for specialty in ("Cardiologia", "Ortopedia"):
            response = self.client.post(
                "/api/matchmaking",
                json={
                    "modo": "busca_tradicional",
                    "pacienteId": 3,
                    "especialidade": specialty,
                },
            )
            self.assertEqual(response.status_code, 200)
            matches = [
                item for item in response.get_json()["recomendacoes"]
                if item["id"] == 5
            ]
            self.assertEqual(len(matches), 1)

    def test_manual_search_does_not_claim_triage_or_accept_symptoms_as_filters(self):
        response = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "especialidade": "Cardiologia",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["triagem"]["realizada"])
        self.assertEqual(response.get_json()["modo"], "busca_tradicional")

        symptom_filter = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "busca_tradicional",
                "pacienteId": 3,
                "necessidade": "dor no joelho",
            },
        )
        self.assertEqual(symptom_filter.status_code, 400)

    def test_missing_schedule_produces_no_slots_and_cannot_be_booked(self):
        doctor = self.repository.get_by_id("medicos", 4)
        doctor.pop("agenda", None)
        self.repository.replace("medicos", doctor)
        future_date = (date.today() + timedelta(days=30)).isoformat()

        availability = self.client.get(
            f"/api/medicos/4/disponibilidade?data={future_date}"
        )
        self.assertEqual(availability.status_code, 200)
        self.assertFalse(availability.get_json()["verificada"])
        self.assertEqual(availability.get_json()["horarios"], [])
        requested_availability = self.client.get(
            f"/api/medicos/4/disponibilidade?data={future_date}&hora=09:00"
        )
        self.assertEqual(requested_availability.status_code, 200)
        self.assertEqual(requested_availability.get_json()["horarios"], [])

        booking = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": 3,
                "medicoId": 4,
                "data": future_date,
                "hora": "09:00",
            },
        )
        self.assertEqual(booking.status_code, 400)

    def test_booking_rechecks_availability_and_supports_idempotent_requests(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        payload = {
            "pacienteId": 3,
            "medicoId": 4,
            "data": future_date,
            "hora": "09:00",
            "clientRequestId": "booking-test-stable-key",
        }
        created = self.client.post("/api/agendamentos", json=payload)
        self.assertEqual(created.status_code, 201)
        stored = self.repository.get_by_id("agendamentos", created.get_json()["id"])
        self.assertEqual(len(stored["slotLocks"]), 30)
        self.assertNotIn("slotLocks", created.get_json())
        repeated = self.client.post("/api/agendamentos", json=payload)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.get_json()["id"], created.get_json()["id"])

        conflicting = self.client.post(
            "/api/agendamentos",
            json={**payload, "clientRequestId": "different-request-key"},
        )
        self.assertEqual(conflicting.status_code, 409)

    def test_blocked_slot_is_reported_unavailable_and_cannot_be_reserved(self):
        future_date = (date.today() + timedelta(days=30)).isoformat()
        doctor = self.repository.get_by_id("medicos", 4)
        doctor["agenda"]["bloqueios"] = [
            {"data": future_date, "inicio": "09:00", "fim": "09:30"}
        ]
        self.repository.replace("medicos", doctor)

        availability = self.client.get(
            f"/api/medicos/4/disponibilidade?data={future_date}&hora=09:00"
        )
        self.assertEqual(availability.status_code, 200)
        self.assertFalse(availability.get_json()["horarios"][0]["disponivel"])

        booking = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": 3,
                "medicoId": 4,
                "data": future_date,
                "hora": "09:00",
            },
        )
        self.assertEqual(booking.status_code, 409)

    def test_matchmaking_blocks_urgent_symptoms_outside_conversation(self):
        response = self.client.post(
            "/api/matchmaking",
            json={
                "paciente_id": 3,
                "necessidade": "dor no peito e falta de ar",
                "sintomas": ["dor no peito", "falta de ar"],
            },
        )

        self.assertEqual(response.status_code, 409)
        self.assertIn("192", response.get_json()["erro"])

    def test_matchmaking_uses_confirmed_triage_and_validates_selected_specialty(self):
        triage = self.create_pending_triage()
        triage_id = triage["id"]

        response = self.client.post(
            "/api/matchmaking",
            json={
                "triagemId": triage_id,
                "especialidade": "Clínica Geral",
            },
        )

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result["triagem"]["id"], triage_id)
        self.assertEqual(
            [item["id"] for item in result["recomendacoes"]],
            [2],
        )
        self.assertEqual(
            result["recomendacoes"][0]["correspondencia"]["tipo"],
            "exata",
        )
        persisted = self.client.get(
            f"/api/triagem/conversas/{triage_id}"
        ).get_json()
        self.assertEqual(
            persisted["matchmaking"]["ultimaBusca"]["profissionaisIds"],
            [2],
        )

        rejected = self.client.post(
            "/api/matchmaking",
            json={
                "triagemId": triage_id,
                "especialidade": "Ortopedia",
            },
        )
        self.assertEqual(rejected.status_code, 400)

    def test_matchmaking_requires_a_completed_triage(self):
        created = self.client.post(
            "/api/triagem/conversas",
            json={"pacienteId": 3},
        )

        response = self.client.post(
            "/api/matchmaking",
            json={"triagemId": created.get_json()["id"]},
        )

        self.assertEqual(response.status_code, 409)

    def test_patient_can_match_with_own_completed_triage(self):
        patient_client = self.app.test_client()
        login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
        triage = self.create_pending_triage(
            client=patient_client,
            headers=headers,
        )
        conversation_id = triage["id"]

        result = patient_client.post(
            "/api/matchmaking",
            json={
                "modo": "pre_triagem",
                "triagemId": conversation_id,
                "especialidade": "Cardiologia",
            },
            headers=headers,
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(
            [item["id"] for item in result.get_json()["recomendacoes"]],
            [4],
        )

    def test_matchmaking_rejects_another_patients_triage(self):
        triage = self.create_pending_triage()
        other_patient = self.client.post(
            "/api/cadastro",
            json={
                "nome": "Outro paciente",
                "email": f"outro-{uuid4().hex}@example.com",
                "senha": "senha-segura",
                "tipo": "paciente",
            },
        ).get_json()["usuario"]

        response = self.client.post(
            "/api/matchmaking",
            json={
                "pacienteId": other_patient["id"],
                "triagemId": triage["id"],
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_appointment_can_be_linked_to_matching_triage(self):
        triage = self.create_pending_triage()
        future_date = (date.today() + timedelta(days=30)).isoformat()
        match = self.client.post(
            "/api/matchmaking",
            json={
                "modo": "pre_triagem",
                "triagemId": triage["id"],
                "especialidade": "Cardiologia",
            },
        )
        self.assertEqual(match.status_code, 200)

        response = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": 3,
                "medicoId": 4,
                "data": future_date,
                "hora": "09:00",
                "triagemId": triage["id"],
            },
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["triagemId"], triage["id"])
        self.assertEqual(response.get_json()["triagem_id"], triage["id"])

        other_patient = self.client.post(
            "/api/cadastro",
            json={
                "nome": "Paciente sem vínculo",
                "email": f"sem-vinculo-{uuid4().hex}@example.com",
                "senha": "senha-segura",
                "tipo": "paciente",
            },
        ).get_json()["usuario"]
        mismatched = self.client.post(
            "/api/agendamentos",
            json={
                "pacienteId": other_patient["id"],
                "medicoId": 4,
                "data": future_date,
                "hora": "10:00",
                "triagemId": triage["id"],
            },
        )
        self.assertEqual(mismatched.status_code, 400)


    def test_matchmaking_excludes_inactive_doctors(self):
        doctor = self.repository.get_by_id("medicos", 4)
        doctor["status"] = "inativo"
        self.repository.replace("medicos", doctor)

        response = self.client.post(
            "/api/matchmaking",
            json={"modo": "busca_tradicional", "paciente_id": 3, "especialidade": "Cardiologia"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            4, [item["id"] for item in response.get_json()["recomendacoes"]]
        )

    def test_patient_matchmaking_is_limited_to_its_own_profile(self):
        client = self.app.test_client()
        registration = client.post(
            "/api/cadastro",
            json={
                "nome": "Paciente novo",
                "email": f"paciente-{uuid4().hex}@example.com",
                "senha": "senha-segura",
                "tipo": "paciente",
            },
        )
        user = registration.get_json()["usuario"]
        login = client.post(
            "/api/login",
            json={"email": user["email"], "senha": "senha-segura"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}

        own_match = client.post(
            "/api/matchmaking",
            json={"modo": "busca_tradicional", "paciente_id": user["id"], "especialidade": "Cardiologia"},
            headers=headers,
        )
        other_match = client.post(
            "/api/matchmaking",
            json={"modo": "busca_tradicional", "paciente_id": 3, "especialidade": "Cardiologia"},
            headers=headers,
        )

        self.assertEqual(own_match.status_code, 200)
        self.assertEqual(other_match.status_code, 403)

    def test_historico_and_triagem_routes(self):
        historico = self.client.get('/api/historico')
        self.assertEqual(historico.status_code, 200)
        self.assertIsInstance(historico.get_json(), list)

        triagem = self.client.post('/api/triagem', json={
            'paciente_id': 3,
            'necessidade': 'dor no peito',
            'sintomas': ['dor no peito'],
        })
        self.assertEqual(triagem.status_code, 400)
        self.assertIn('pré-triagem', triagem.get_json()['erro'])

        medico = self.client.get('/api/medicos/2')
        self.assertEqual(medico.status_code, 200)
        self.assertEqual(medico.get_json()['id'], 2)

    def test_conversational_triage_persists_context_and_collects_preferences(self):
        patient_client = self.app.test_client()
        login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
        created = patient_client.post(
            "/api/triagem/conversas",
            json={},
            headers=headers,
        )
        self.assertEqual(created.status_code, 201)
        conversation_id = created.get_json()["id"]
        self.assertIn("não é um diagnóstico", created.get_json()["mensagens"][0]["conteudo"])

        first = patient_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "Estou com dor de ouvido há 3 dias, piorando"},
            headers=headers,
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.get_json()["estado"], "safety_review")

        screened = patient_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "não"},
            headers=headers,
        )
        self.assertEqual(screened.status_code, 200)
        self.assertEqual(screened.get_json()["aguardando"], "associados")
        self.assertEqual(screened.get_json()["dados"]["duracao"], "ha 3 dias")
        self.assertEqual(screened.get_json()["dados"]["evolucao"], "piorando")

        answered = patient_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "nenhum outro sintoma"},
            headers=headers,
        )
        self.assertEqual(answered.status_code, 200)
        self.assertEqual(answered.get_json()["estado"], "triage_summary")
        self.assertIn(
            "Otorrinolaringologia",
            answered.get_json()["especialidades_sugeridas"][
                "sugeridas_preliminarmente"
            ],
        )
        self.assertIn("não é um diagnóstico", answered.get_json()["resumo"])

        confirmation = patient_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "sim"},
            headers=headers,
        )
        self.assertEqual(confirmation.get_json()["aguardando"], "data_desejada")

        invalid_date = patient_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "10/11/2026"},
            headers=headers,
        )
        self.assertEqual(invalid_date.status_code, 400)

        valid_date = (date.today() + timedelta(days=10)).isoformat()
        date_response = patient_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": valid_date},
            headers=headers,
        )
        self.assertEqual(date_response.status_code, 200)
        self.assertEqual(date_response.get_json()["aguardando"], "periodo")

        period = patient_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "manhã"},
            headers=headers,
        )
        self.assertEqual(period.get_json()["aguardando"], "modalidade")

        modality = patient_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "online"},
            headers=headers,
        )
        self.assertEqual(modality.status_code, 200)
        self.assertEqual(modality.get_json()["aguardando"], "localizacao_match")

        location = patient_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "pular"},
            headers=headers,
        )
        self.assertEqual(location.get_json()["aguardando"], "genero_profissional_match")

        modality = patient_client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "pular"},
            headers=headers,
        )
        saved = modality.get_json()
        self.assertEqual(saved["estado"], "pending_matchmaking")
        self.assertEqual(
            saved["matchmaking"]["estado"],
            "pending_matchmaking",
        )
        self.assertFalse(saved["matchmaking"]["agendamento_confirmado"])
        self.assertFalse(
            saved["matchmaking"]["verificacao_disponibilidade_realizada"]
        )
        self.assertEqual(saved["preferencias"]["modalidade"], "online")

        fetched = patient_client.get(
            f"/api/triagem/conversas/{conversation_id}",
            headers=headers,
        )
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(len(fetched.get_json()["mensagens"]), 20)
        self.assertEqual(
            patient_client.get(
                "/api/triagem/conversas",
                headers=headers,
            ).get_json()[0]["id"],
            conversation_id,
        )
        self.assertEqual(
            patient_client.post(
                f"/api/triagem/conversas/{conversation_id}/mensagens",
                json={"mensagem": "continuar"},
                headers=headers,
            ).status_code,
            409,
        )

    def test_conversational_triage_detects_urgent_signals_and_stops_flow(self):
        created = self.client.post(
            "/api/triagem/conversas",
            json={"pacienteId": 3},
        )
        conversation_id = created.get_json()["id"]
        response = self.client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={
                "mensagem": (
                    "Estou com pressão no peito e falta de ar agora"
                )
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["estado"], "urgent_referral")
        self.assertTrue(response.get_json()["dados"]["sinais_alerta"])
        last_message = response.get_json()["mensagens"][-1]["conteudo"]
        self.assertIn("192", last_message)
        self.assertNotIn("diagnóstico", last_message)
        self.assertEqual(
            self.client.patch(
                f"/api/triagem/conversas/{conversation_id}",
                json={"correcoes": {"queixa_principal": "dor leve"}},
            ).status_code,
            409,
        )

    def test_conversational_triage_answers_questions_without_losing_symptoms(self):
        created = self.client.post(
            "/api/triagem/conversas",
            json={"pacienteId": 3},
        )
        conversation_id = created.get_json()["id"]
        endpoint = (
            f"/api/triagem/conversas/{conversation_id}/mensagens"
        )

        greeting = self.client.post(
            endpoint,
            json={"mensagem": "Oi"},
        ).get_json()
        self.assertEqual(greeting["aguardando"], "queixa_principal")
        self.assertIn("Pode me contar", greeting["mensagens"][-1]["conteudo"])

        medication_question = self.client.post(
            endpoint,
            json={"mensagem": "Qual remédio posso tomar?"},
        ).get_json()
        self.assertEqual(
            medication_question["aguardando"],
            "queixa_principal",
        )
        self.assertIn(
            "não posso indicar remédios",
            medication_question["mensagens"][-1]["conteudo"].casefold(),
        )

        clarification = self.client.post(
            endpoint,
            json={"mensagem": "Pode repetir?"},
        ).get_json()
        self.assertEqual(clarification["aguardando"], "queixa_principal")
        self.assertIn("principal motivo", clarification["mensagens"][-1]["conteudo"])

        symptom_question = self.client.post(
            endpoint,
            json={
                "mensagem": (
                    "Estou com dor de ouvido há 3 dias, pode me dizer "
                    "o que eu tenho?"
                )
            },
        ).get_json()
        self.assertEqual(symptom_question["aguardando"], "safety_screen")
        self.assertIn("dor de ouvido", symptom_question["dados"]["queixa_principal"])
        self.assertIn("Entendi.", symptom_question["mensagens"][-1]["conteudo"])
        self.assertNotIn("agradeço", symptom_question["mensagens"][-1]["conteudo"].lower())

        urgent_question = self.client.post(
            endpoint,
            json={"mensagem": "Estou com dor no peito e falta de ar"},
        ).get_json()
        self.assertEqual(urgent_question["estado"], "urgent_referral")
        self.assertIn("192", urgent_question["mensagens"][-1]["conteudo"])

    def test_conversational_triage_adapts_questions_and_accepts_corrections(self):
        created = self.client.post(
            "/api/triagem/conversas",
            json={"pacienteId": 3},
        )
        conversation_id = created.get_json()["id"]
        first = self.client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={
                "mensagem": (
                    "Tenho dor abdominal há 2 dias, intensidade 5 de 10 "
                    "e está melhorando"
                )
            },
        ).get_json()
        self.assertEqual(first["aguardando"], "safety_screen")
        self.assertEqual(first["dados"]["duracao"], "ha 2 dias")
        self.assertEqual(first["dados"]["intensidade"], "5/10")
        self.assertEqual(first["dados"]["evolucao"], "melhorando")

        after_safety = self.client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "não"},
        ).get_json()
        self.assertEqual(after_safety["aguardando"], "associados")

        summary = self.client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "nenhum"},
        ).get_json()
        self.assertEqual(summary["estado"], "triage_summary")

        corrected = self.client.patch(
            f"/api/triagem/conversas/{conversation_id}",
            json={
                "correcoes": {
                    "localizacao": "lado direito do abdômen",
                    "evolucao": "continua igual",
                }
            },
        )
        self.assertEqual(corrected.status_code, 200)
        self.assertEqual(
            corrected.get_json()["dados"]["localizacao"],
            "lado direito do abdômen",
        )
        self.assertEqual(
            corrected.get_json()["dados"]["evolucao"],
            "continua igual",
        )

    def test_conversational_triage_limits_access_and_requires_authentication(self):
        anonymous = self.app.test_client()
        self.assertEqual(
            anonymous.post("/api/triagem/conversas", json={}).status_code,
            401,
        )
        patient_client = self.app.test_client()
        patient_login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        patient_headers = {
            "Authorization": f"Bearer {patient_login.get_json()['token']}"
        }
        created = patient_client.post(
            "/api/triagem/conversas",
            json={},
            headers=patient_headers,
        )
        self.assertEqual(created.status_code, 201)
        conversation_id = created.get_json()["id"]

        another_registration = self.client.post(
            "/api/cadastro",
            json={
                "nome": "Paciente de teste",
                "email": f"triagem-{uuid4().hex}@example.com",
                "senha": "senha-segura",
                "tipo": "paciente",
            },
        )
        another_client = self.app.test_client()
        another_login = another_client.post(
            "/api/login",
            json={
                "email": another_registration.get_json()["usuario"]["email"],
                "senha": "senha-segura",
            },
        )
        another_headers = {
            "Authorization": f"Bearer {another_login.get_json()['token']}"
        }
        self.assertEqual(
            another_client.get(
                f"/api/triagem/conversas/{conversation_id}",
                headers=another_headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            patient_client.delete(
                f"/api/triagem/conversas/{conversation_id}",
                headers=patient_headers,
            ).status_code,
            200,
        )

    def test_triage_specialty_suggestion_requires_a_registered_match(self):
        self.repository.collections["especialidades"] = []
        self.repository.collections["medicos"] = []
        created = self.client.post(
            "/api/triagem/conversas",
            json={"pacienteId": 3},
        )
        conversation_id = created.get_json()["id"]
        self.client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "Minha pele está com coceira há 2 dias"},
        )
        self.client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "não"},
        )
        response = self.client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "nenhum"},
        )
        for _ in range(8):
            if response.get_json()["estado"] == "triage_summary":
                break
            response = self.client.post(
                f"/api/triagem/conversas/{conversation_id}/mensagens",
                json={"mensagem": "não sei"},
            )
        self.assertEqual(response.get_json()["estado"], "triage_summary")
        suggestions = response.get_json()["especialidades_sugeridas"]
        self.assertEqual(suggestions["sugeridas_preliminarmente"], [])
        self.assertEqual(suggestions["cadastradas_no_sistema"], [])
        self.assertIn(
            "não há correspondência de especialidade confirmada",
            response.get_json()["resumo"].lower(),
        )

    def test_triage_understands_informal_portuguese_and_common_typos(self):
        examples = (
            ("to com dor de cabesa", "neurologico"),
            ("to com dor de cabesaaaa", "neurologico"),
            ("minha cabeca ta latejando", "neurologico"),
            ("minha barriga ta doeno muito", "digestivo"),
            ("meu joelho ta dueno", "musculoesqueletico"),
            ("to sentindo dor nas costa", "musculoesqueletico"),
            ("minha vista ta embassada", "ocular"),
            ("nao consigo enxergar direito", "ocular"),
            ("meu ouvido ta doendo", "otologico"),
            ("to com dificudade pra respirar", "respiratorio"),
            ("meu coracao ta batendo rapido", "cardiovascular"),
            ("to enjoado", "digestivo"),
            ("to com anciedade", "saude_mental"),
            ("minha barriga ta queimando", "digestivo"),
            ("to com falta de ar", "respiratorio"),
            ("to com dor no peito", "dor"),
            ("to sentindo varias dores", "dor"),
            ("minha garganta ta arranhando", "otologico"),
            ("to tossindo muito", "respiratorio"),
            ("sinto queimacao no peito", "dor"),
            ("to muito cansado sem motivo", "fadiga"),
        )
        for message, expected_category in examples:
            with self.subTest(message=message):
                self.assertIn(expected_category, classify_categories(message))

        self.assertNotIn(
            "neurologico",
            classify_categories("não tenho dor de cabeça"),
        )
        self.assertTrue(
            detect_urgent_signals("De repente, começou uma dor no peito")
        )
        self.assertFalse(detect_urgent_signals("Não estou com dor no peito"))
        self.assertEqual(
            infer_fields("Estou com dor de cabeça há 3 dias")["duracao"],
            "ha 3 dias",
        )
        self.assertEqual(
            infer_fields("A dor aparece e desaparece")["frequencia"],
            "intermitente",
        )
        self.assertEqual(
            infer_fields("Começa e depois passa")["frequencia"],
            "intermitente",
        )
        self.assertEqual(
            infer_fields("Sinto um desconforto quando ando")["circunstancias"],
            "quando ando",
        )
        self.assertEqual(
            infer_fields("Sinto dor de cabeça sem outras informações"),
            {"localizacao": ["cabeca"]},
        )

        created = self.client.post(
            "/api/triagem/conversas",
            json={"pacienteId": 3},
        )
        conversation_id = created.get_json()["id"]
        original = "to com dor de cabesa"
        response = self.client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": original},
        )
        saved = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(saved["dados"]["queixa_principal"], original)
        self.assertIn("neurologico", saved["dados"]["categorias"])
        self.assertEqual(saved["mensagens"][-2]["conteudo"], original)
        self.assertEqual(
            saved["motor_interpretacao"]["provedor"], "regras_locais"
        )
        self.assertEqual(
            saved["interpretacoes"][0]["texto_normalizado"],
            "to com dor de cabeca",
        )

    def test_unclear_message_asks_where_the_patient_feels_it(self):
        created = self.client.post(
            "/api/triagem/conversas",
            json={"pacienteId": 3},
        )
        conversation_id = created.get_json()["id"]
        first = self.client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "não sei explicar direito"},
        ).get_json()
        self.assertEqual(first["aguardando"], "safety_screen")

        after_safety = self.client.post(
            f"/api/triagem/conversas/{conversation_id}/mensagens",
            json={"mensagem": "não"},
        ).get_json()

        self.assertEqual(after_safety["aguardando"], "localizacao")
        self.assertIn(
            "não sei explicar direito",
            [item["conteudo"] for item in after_safety["mensagens"]],
        )

    def test_frontend_contract_routes(self):
        email = f'maria-{uuid4().hex}@AgendaMed.com'
        cadastro = self.client.post('/api/cadastro', json={
            'nome': 'Maria Souza',
            'email': email,
            'senha': '123456',
            'tipo': 'paciente'
        })
        self.assertEqual(cadastro.status_code, 201)
        self.assertIn('usuario', cadastro.get_json())
        self.assertIn(
            email.lower(),
            [user['email'].lower() for user in self.client.get('/api/usuarios').get_json()],
        )
        self.assertIn(
            email.lower(),
            [patient['email'].lower() for patient in self.client.get('/api/pacientes').get_json()],
        )

        agenda = self.client.post('/api/agenda', json={
            'pacienteId': 3,
            'medicoId': 2,
            'data': '2099-09-25',
            'hora': '16:00',
            'status': 'agendado',
            'pacienteNome': 'Sabrina',
            'medicoNome': 'Dr. Altemar',
            'medicoEspecialidade': 'Clínica Geral'
        })
        self.assertEqual(agenda.status_code, 201)
        self.assertEqual(agenda.get_json()['pacienteId'], 3)

        perfil = self.client.get('/api/perfil/3')
        self.assertEqual(perfil.status_code, 200)
        self.assertEqual(perfil.get_json()['id'], 3)

        perfil_update = self.client.put('/api/perfil/3', json={
            'telefone': '(11) 98888-9999',
            'dataNascimento': '1990-04-12'
        })
        self.assertEqual(perfil_update.status_code, 200)
        self.assertEqual(perfil_update.get_json()['telefone'], '(11) 98888-9999')

    def test_frontend_delete_and_legacy_agenda_contract(self):
        agenda = self.client.get('/api/agenda')
        self.assertEqual(agenda.status_code, 200)
        self.assertIn('pacienteId', agenda.get_json()[0])
        self.assertIn('medicoId', agenda.get_json()[0])

        medico = self.client.post('/api/medicos', json={
            'nome': 'Médico temporário',
            'especialidade': 'Pediatria'
        })
        medico_id = medico.get_json()['id']
        self.assertEqual(self.client.delete(f'/api/medicos/{medico_id}').status_code, 200)

        paciente = self.client.post('/api/pacientes', json={
            'nome': 'Paciente temporário',
            'email': f'temp-{uuid4().hex}@example.com'
        })
        paciente_id = paciente.get_json()['id']
        self.assertEqual(self.client.delete(f'/api/pacientes/{paciente_id}').status_code, 200)

        novo_agendamento = self.client.post('/api/agenda', json={
            'pacienteId': 3,
            'medicoId': 2,
            'data': '2099-09-30',
            'hora': '10:00'
        })
        agendamento_id = novo_agendamento.get_json()['id']
        self.assertEqual(self.client.delete(f'/api/agenda/{agendamento_id}').status_code, 200)

    def test_clinica_crud_contract(self):
        criada = self.client.post('/api/clinicas', json={'nome': 'Clínica Teste'})
        self.assertEqual(criada.status_code, 201)
        clinica = criada.get_json()
        encontrada = self.client.get(f"/api/clinicas/{clinica['id']}")
        self.assertEqual(encontrada.status_code, 200)
        self.assertEqual(encontrada.get_json()['nome'], 'Clínica Teste')

        atualizada_put = self.client.put(
            f"/api/clinicas/{clinica['id']}",
            json={'nome': 'Clínica Atualizada por PUT'},
        )
        self.assertEqual(atualizada_put.status_code, 200)
        self.assertEqual(
            atualizada_put.get_json()['nome'],
            'Clínica Atualizada por PUT',
        )

        atualizada = self.client.post('/api/clinicas', json={**clinica, 'nome': 'Clínica Atualizada'})
        self.assertEqual(atualizada.status_code, 200)
        self.assertEqual(atualizada.get_json()['nome'], 'Clínica Atualizada')
        self.assertEqual(self.client.delete(f"/api/clinicas/{clinica['id']}").status_code, 200)
        self.assertEqual(
            self.client.get(f"/api/clinicas/{clinica['id']}").status_code,
            404,
        )

    def test_authenticated_users_can_list_clinics_but_only_admins_can_create(self):
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/api/clinicas").status_code, 200)

        patient = self.app.test_client()
        login = patient.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}

        listed = patient.get("/api/clinicas", headers=headers)
        self.assertEqual(listed.status_code, 200)
        self.assertIsInstance(listed.get_json(), list)
        denied = patient.post(
            "/api/clinicas",
            json={"nome": "Clínica sem autorização"},
            headers=headers,
        )
        self.assertEqual(denied.status_code, 403)

    def test_specialty_crud_and_role_restrictions(self):
        specialties_url = "/api/especialidades"
        created = self.client.post(
            specialties_url,
            json={"nome": "Dermatologia", "descricao": "Especialidade teste"},
        )
        self.assertEqual(created.status_code, 201)
        specialty_id = created.get_json()["id"]

        self.assertEqual(self.client.get(specialties_url).status_code, 200)
        fetched = self.client.get(f"{specialties_url}/{specialty_id}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.get_json()["nome"], "Dermatologia")

        updated = self.client.patch(
            f"{specialties_url}/{specialty_id}",
            json={"descricao": "Descrição atualizada"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(
            updated.get_json()["descricao"],
            "Descrição atualizada",
        )

        deleted = self.client.delete(f"{specialties_url}/{specialty_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(
            self.client.get(f"{specialties_url}/{specialty_id}").status_code,
            404,
        )

        patient_client = self.app.test_client()
        patient_login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        patient_headers = {
            "Authorization": f"Bearer {patient_login.get_json()['token']}"
        }
        denied = patient_client.post(
            specialties_url,
            json={"nome": "Não autorizado"},
            headers=patient_headers,
        )
        self.assertEqual(denied.status_code, 403)

    def test_history_crud_requires_admin(self):
        history_url = "/api/historico"
        created = self.client.post(
            history_url,
            json={"descricao": "Evento para teste", "tipo": "consulta"},
        )
        self.assertEqual(created.status_code, 201)
        history_id = created.get_json()["id"]

        fetched = self.client.get(f"{history_url}/{history_id}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.get_json()["descricao"], "Evento para teste")

        updated = self.client.put(
            f"{history_url}/{history_id}",
            json={"descricao": "Evento atualizado", "id": 999},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["id"], history_id)
        self.assertEqual(updated.get_json()["descricao"], "Evento atualizado")

        deleted = self.client.delete(f"{history_url}/{history_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(
            self.client.get(f"{history_url}/{history_id}").status_code,
            404,
        )

    def test_global_settings_crud(self):
        settings_url = "/api/config"
        self.assertEqual(self.client.get(settings_url).get_json()["tema"], "light")

        replaced = self.client.put(
            settings_url,
            json={"idioma": "pt-BR"},
        )
        self.assertEqual(replaced.status_code, 200)
        self.assertEqual(replaced.get_json(), {"idioma": "pt-BR"})

        patched = self.client.patch(
            settings_url,
            json={"notificacoes": False},
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.get_json()["idioma"], "pt-BR")
        self.assertFalse(patched.get_json()["notificacoes"])

        deleted = self.client.delete(settings_url)
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get(settings_url).get_json(), {})
        self.assertEqual(self.client.delete(settings_url).status_code, 404)

    def test_user_settings_crud_is_limited_to_owner_or_admin(self):
        settings_url = "/api/configuracoes-usuario"
        patient_client = self.app.test_client()
        patient_login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        patient_headers = {
            "Authorization": f"Bearer {patient_login.get_json()['token']}"
        }

        created = patient_client.post(
            settings_url,
            json={"tema": "escuro", "notificacoes": True},
            headers=patient_headers,
        )
        self.assertEqual(created.status_code, 201)
        setting_id = created.get_json()["id"]
        self.assertEqual(created.get_json()["usuarioId"], 3)

        self.assertEqual(
            patient_client.get(settings_url, headers=patient_headers).get_json(),
            [created.get_json()],
        )
        fetched = patient_client.get(
            f"{settings_url}/{setting_id}",
            headers=patient_headers,
        )
        self.assertEqual(fetched.status_code, 200)

        updated = patient_client.patch(
            f"{settings_url}/{setting_id}",
            json={"tema": "claro", "usuarioId": 1},
            headers=patient_headers,
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["tema"], "claro")
        self.assertEqual(updated.get_json()["usuarioId"], 3)

        second_registration = self.client.post(
            "/api/cadastro",
            json={
                "nome": "Outro paciente",
                "email": f"outro-{uuid4().hex}@example.com",
                "senha": "senha-segura",
                "tipo": "paciente",
            },
        )
        self.assertEqual(second_registration.status_code, 201)
        second_client = self.app.test_client()
        second_login = second_client.post(
            "/api/login",
            json={
                "email": second_registration.get_json()["usuario"]["email"],
                "senha": "senha-segura",
            },
        )
        second_headers = {
            "Authorization": f"Bearer {second_login.get_json()['token']}"
        }
        self.assertEqual(
            second_client.get(
                f"{settings_url}/{setting_id}",
                headers=second_headers,
            ).status_code,
            403,
        )

        self.assertEqual(
            self.client.get(settings_url).status_code,
            200,
        )
        self.assertIn(
            setting_id,
            [item["id"] for item in self.client.get(settings_url).get_json()],
        )
        self.assertEqual(
            patient_client.delete(
                f"{settings_url}/{setting_id}",
                headers=patient_headers,
            ).status_code,
            200,
        )
        self.assertEqual(
            patient_client.get(
                f"{settings_url}/{setting_id}",
                headers=patient_headers,
            ).status_code,
            404,
        )

    def test_accessibility_preferences_are_validated_persisted_and_private(self):
        patient_client = self.app.test_client()
        login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        patient_headers = {"Authorization": f"Bearer {login.get_json()['token']}"}

        empty = patient_client.get(
            "/api/preferencias/acessibilidade",
            headers=patient_headers,
        )
        self.assertEqual(empty.status_code, 200)
        self.assertIsNone(empty.get_json()["preferences"])

        saved = patient_client.put(
            "/api/preferencias/acessibilidade",
            json={
                "preferences": {
                    "fontSize": "large",
                    "theme": "dark",
                    "reduceMotion": True,
                }
            },
            headers=patient_headers,
        )
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.get_json()["preferences"]["fontSize"], "large")
        self.assertEqual(saved.get_json()["preferences"]["theme"], "dark")
        self.assertTrue(saved.get_json()["preferences"]["reduceMotion"])

        reloaded = patient_client.get(
            "/api/preferencias/acessibilidade",
            headers=patient_headers,
        )
        self.assertEqual(reloaded.get_json(), saved.get_json())
        self.assertEqual(
            self.repository.get_all("configuracoes_usuario")[-1]["usuarioId"],
            3,
        )

        invalid = patient_client.put(
            "/api/preferencias/acessibilidade",
            json={"preferences": {"theme": "external-url"}},
            headers=patient_headers,
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(
            patient_client.put(
                "/api/preferencias/acessibilidade",
                json={
                    "usuarioId": 1,
                    "preferences": {"theme": "light"},
                },
                headers=patient_headers,
            ).status_code,
            400,
        )

        doctor_client = self.app.test_client()
        doctor_login = doctor_client.post(
            "/api/login",
            json={"email": "altemar@clinica.com", "senha": "123456"},
        )
        doctor_headers = {"Authorization": f"Bearer {doctor_login.get_json()['token']}"}
        self.assertIsNone(
            doctor_client.get(
                "/api/preferencias/acessibilidade",
                headers=doctor_headers,
            ).get_json()["preferences"]
        )
        self.assertEqual(
            doctor_client.put(
                "/api/preferencias/acessibilidade",
                json={"preferences": {"theme": "light"}},
                headers=doctor_headers,
            ).status_code,
            200,
        )
        self.assertEqual(
            patient_client.get(
                "/api/preferencias/acessibilidade",
                headers=patient_headers,
            ).get_json()["preferences"]["theme"],
            "dark",
        )

    def test_accessibility_preferences_reuse_legacy_user_setting(self):
        self.repository.insert(
            "configuracoes_usuario",
            {
                "id": 101,
                "usuarioId": 3,
                "chave": "callmed.matchmaking.favoritos",
            },
        )
        patient_client = self.app.test_client()
        login = patient_client.post(
            "/api/login",
            json={"email": "sabrina@AgendaMed.com", "senha": "123456"},
        )
        headers = {"Authorization": f"Bearer {login.get_json()['token']}"}

        saved = patient_client.put(
            "/api/preferencias/acessibilidade",
            json={"preferences": {"theme": "dark"}},
            headers=headers,
        )
        self.assertEqual(saved.status_code, 200)
        records = [
            record
            for record in self.repository.get_all("configuracoes_usuario")
            if str(record.get("usuarioId")) == "3"
        ]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["tipo"], "acessibilidade")
        self.assertEqual(records[0]["preferences"]["theme"], "dark")


class MongoRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.collections = {
            name: MagicMock()
            for name in (
                "usuarios",
                "pacientes",
                "medicos",
                "clinicas",
                "especialidades",
                "agendamentos",
                "configuracoes",
                "configuracoes_usuario",
                "logs",
                "triagens",
                "notificacoes",
            )
        }
        self.repository = MongoRepository(SimpleNamespace(**self.collections))

    def test_booking_lock_indexes_cover_slots_segments_and_idempotency(self):
        appointments = self.collections["agendamentos"]
        appointments.create_index.assert_any_call(
            [("slotLocks", 1)],
            unique=True,
            partialFilterExpression={
                "slotAtivo": True,
                "slotLocks": {"$type": "array"},
            },
            name="uniq_active_appointment_time_segments",
        )
        appointments.create_index.assert_any_call(
            [("clientRequestId", 1)],
            unique=True,
            partialFilterExpression={"clientRequestId": {"$type": "string"}},
            name="uniq_appointment_request_id",
        )

    def test_lists_records_from_existing_database_collections(self):
        self.collections["medicos"].find.return_value = [
            {"_id": "mongo-id", "id": 7, "nome": "Médico"}
        ]

        records = self.repository.get_all("medicos")

        self.assertEqual(records, [{"id": 7, "nome": "Médico"}])
        self.collections["medicos"].find.assert_called_once_with({})

    def test_gender_query_normalizes_and_filters_in_mongodb(self):
        self.collections["medicos"].aggregate.return_value = [
            {"_id": "mongo-id", "id": 7, "nome": "Profissional"}
        ]

        records = self.repository.find_doctors_by_gender("feminino")

        self.assertEqual(records, [{"id": 7, "nome": "Profissional"}])
        pipeline = self.collections["medicos"].aggregate.call_args.args[0]
        self.assertIn(
            {"$match": {"_callmedGenderRaw": "feminino"}},
            pipeline,
        )
        self.assertIn("$generoProfissional", repr(pipeline))

    def test_gender_query_rejects_unrecognized_filters(self):
        with self.assertRaises(ValueError):
            self.repository.find_doctors_by_gender("indefinido")

    def test_inserts_accounts_and_appointments_into_mapped_collections(self):
        account = {"id": 8, "nome": "Paciente"}
        appointment = {"id": 9, "pacienteId": 8, "medicoId": 4}

        self.repository.insert("usuarios", account)
        self.collections["usuarios"].insert_one.assert_called_once_with(account)

        self.repository.insert("agendamentos", appointment)
        self.collections["agendamentos"].insert_one.assert_called_once_with(
            appointment
        )

    def test_maps_api_history_and_settings_to_existing_collections(self):
        self.repository.get_all("historico")
        self.collections["logs"].find.assert_called_once_with({})

        self.collections["configuracoes"].find_one.return_value = None
        self.repository.get_document("config")
        self.collections["configuracoes"].find_one.assert_called_once_with()

    def test_updates_the_existing_global_settings_document(self):
        self.collections["configuracoes"].find_one.return_value = {
            "_id": "settings-id"
        }
        settings = {"tema": "dark", "notificacoes": False}

        self.repository.save_document("config", settings)

        self.collections["configuracoes"].update_one.assert_called_once_with(
            {"_id": "settings-id"},
            {"$set": settings},
        )

    def test_replaces_and_deletes_singleton_settings_document(self):
        collection = self.collections["configuracoes"]
        collection.find_one.return_value = {"_id": "settings-id", "old": True}
        replacement = {"_id": "settings-id", "tema": "dark"}

        self.repository.replace_document("config", replacement)

        collection.replace_one.assert_called_once_with(
            {"_id": "settings-id"},
            replacement,
        )
        collection.delete_one.return_value.deleted_count = 1
        self.assertTrue(self.repository.delete_document("config"))
        collection.delete_one.assert_called_once_with({})

    def test_updates_and_deletes_only_the_record_with_matching_numeric_id(self):
        record = {"id": 12, "nome": "Dra. Nova"}
        self.collections["medicos"].find_one.return_value = {
            "_id": "mongo-id",
            **record,
        }
        replace_result = self.collections["medicos"].replace_one.return_value
        replace_result.modified_count = 0
        replace_result.matched_count = 1

        self.repository.replace("medicos", record)
        self.collections["medicos"].replace_one.assert_called_once_with(
            {"_id": "mongo-id"},
            {"_id": "mongo-id", **record},
        )

        self.collections["medicos"].delete_one.return_value.deleted_count = 1
        self.assertTrue(self.repository.delete("medicos", 12))
        self.collections["medicos"].delete_one.assert_called_once_with(
            {"id": 12}
        )

    def test_object_id_documents_are_serialized_with_api_id(self):
        from bson import ObjectId

        object_id = ObjectId()
        self.collections["pacientes"].find_one.return_value = {
            "_id": object_id,
            "nome": "Paciente legado",
        }
        patient = self.repository.get_by_id("pacientes", str(object_id))
        self.assertEqual(patient, {"id": str(object_id), "nome": "Paciente legado"})


class DatabaseModuleTests(unittest.TestCase):
    @patch("repositories.database_module.MongoClient")
    def test_connects_to_remote_database_without_local_database_project(
        self, mongo_client
    ):
        database = MagicMock()
        mongo_client.return_value.__getitem__.return_value = database

        with patch.dict(
            os.environ,
            {"DATABASE_PROJECT_PATH": r"C:\old\local\database"},
        ):
            module = load_database_module(
                mongo_uri="mongodb+srv://example.invalid",
                db_name="callmed_test",
            )

        mongo_client.assert_called_once_with("mongodb+srv://example.invalid")
        mongo_client.return_value.__getitem__.assert_called_once_with(
            "callmed_test"
        )
        self.assertIs(module.client, mongo_client.return_value)
        self.assertIs(module.db, database)
        for collection_name in (
            "usuarios",
            "pacientes",
            "medicos",
            "clinicas",
            "especialidades",
            "agendamentos",
            "configuracoes",
            "configuracoes_usuario",
            "logs",
            "triagens",
            "notificacoes",
        ):
            self.assertIs(
                getattr(module, collection_name),
                database.__getitem__.return_value,
            )
        self.assertEqual(database.__getitem__.call_count, 11)


class CallMedAIProviderTests(unittest.TestCase):
    @staticmethod
    def valid_interpretation(**overrides):
        payload = {
            "assistant_response": "Entendi o que você relatou. Vamos seguir por partes.",
            "normalized_text": "dor no joelho",
            "categories": ["musculoesqueletico"],
            "body_region": "joelho",
            "duration": None,
            "frequency": None,
            "intensity": None,
            "evolution": None,
            "associated_symptoms": [],
            "circumstances": None,
            "next_field": "duracao",
            "uncertain": False,
            "preference_updates": [],
        }
        payload.update(overrides)
        return payload

    def test_provider_requires_a_key_and_external_data_approval(self):
        with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
            OpenAIProvider(None, external_data_approved=True)
        with self.assertRaisesRegex(RuntimeError, "AI_EXTERNAL_DATA_APPROVED"):
            OpenAIProvider("test-key", external_data_approved=False)

    def test_provider_sends_only_redacted_context_and_validates_schema_output(self):
        request_data = {}
        result = self.valid_interpretation(duration="desde ontem")

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return json.dumps({"output_text": json.dumps(result)}).encode()

        def opener(request, timeout):
            request_data["payload"] = json.loads(request.data.decode())
            request_data["authorization"] = request.get_header("Authorization")
            request_data["timeout"] = timeout
            return FakeResponse()

        provider = OpenAIProvider(
            "unit-test-secret",
            external_data_approved=True,
            opener=opener,
        )
        interpretation = provider.interpret(
            "dor no joelho contato teste@example.com CPF 123.456.789-09",
            {
                "queixa_principal": "dor no joelho",
                "pacienteId": 3,
                "email": "teste@example.com",
                "estado_conversa": "asking_followup",
                "aguardando": "duracao",
                "preferencias": {
                    "modalidade": "online",
                    "cidade": "Campinas",
                    "latitude": -22.9,
                    "longitude": -47.0,
                },
                "ultima_pergunta": {"texto": "Faz quanto tempo?"},
                "historico_recente": [
                    {"papel": "assistant", "conteudo": "Faz quanto tempo?"},
                    {
                        "papel": "user",
                        "conteudo": "A dor começou ontem, teste@example.com",
                    },
                ],
            },
        )

        serialized_request = json.dumps(request_data["payload"], ensure_ascii=False)
        self.assertEqual(interpretation["duration"], "desde ontem")
        self.assertEqual(
            interpretation["assistant_response"],
            "Entendi o que você relatou. Vamos seguir por partes.",
        )
        self.assertEqual(request_data["authorization"], "Bearer unit-test-secret")
        self.assertEqual(request_data["timeout"], 12)
        self.assertFalse(request_data["payload"]["store"])
        self.assertTrue(request_data["payload"]["text"]["format"]["strict"])
        self.assertNotIn("pacienteId", serialized_request)
        self.assertNotIn("teste@example.com", serialized_request)
        self.assertNotIn("123.456.789-09", serialized_request)
        self.assertIn("[email removido]", serialized_request)
        self.assertIn("Faz quanto tempo?", serialized_request)
        self.assertIn("historico_recente", serialized_request)
        self.assertIn("Campinas", serialized_request)
        self.assertIn("online", serialized_request)
        self.assertNotIn("latitude", serialized_request)
        self.assertNotIn("longitude", serialized_request)

    def test_schema_validator_rejects_unknown_categories_and_missing_fields(self):
        invalid_category = self.valid_interpretation(categories=["cardiologista"])
        with self.assertRaises(AIProviderError):
            validate_interpretation(invalid_category)

        incomplete = self.valid_interpretation()
        incomplete.pop("uncertain")
        with self.assertRaises(AIProviderError):
            validate_interpretation(incomplete)

    def test_preference_schema_keeps_only_explicit_supported_search_criteria(self):
        payload = self.valid_interpretation(
            preference_updates=[
                {
                    "field": "modalidade",
                    "value": "online",
                    "evidence": "online",
                    "mandatory": False,
                    "explicit": True,
                },
                {
                    "field": "periodo",
                    "value": "madrugada",
                    "evidence": "madrugada",
                    "mandatory": False,
                    "explicit": True,
                },
                {
                    "field": "localizacao",
                    "value": "-8.1,-34.9",
                    "evidence": "-8.1,-34.9",
                    "mandatory": False,
                    "explicit": True,
                },
                {
                    "field": "genero_profissional",
                    "value": "feminino",
                    "evidence": "médica",
                    "mandatory": True,
                    "explicit": False,
                },
            ]
        )

        result = validate_interpretation(payload)

        self.assertEqual(
            result["preference_updates"],
            [
                {
                    "field": "modalidade",
                    "value": "online",
                    "evidence": "online",
                    "mandatory": False,
                    "explicit": True,
                }
            ],
        )
        malformed = self.valid_interpretation(
            preference_updates=[{"field": "modalidade", "value": "online"}]
        )
        with self.assertRaises(AIProviderError):
            validate_interpretation(malformed)
        self.assertFalse(
            TriageService._preference_value_supported_by_evidence(
                "modalidade", "online", "nao quero atendimento online"
            )
        )

    def test_provider_retries_transient_server_errors_and_surfaces_rate_limit(self):
        result = self.valid_interpretation()

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return json.dumps({"output_text": json.dumps(result)}).encode()

        transient_calls = 0

        def recover_after_server_error(_request, timeout):
            nonlocal transient_calls
            transient_calls += 1
            if transient_calls == 1:
                raise HTTPError("https://example.test", 503, "unavailable", {}, None)
            return FakeResponse()

        provider = OpenAIProvider(
            "unit-test-secret",
            external_data_approved=True,
            opener=recover_after_server_error,
        )
        provider.interpret("meu joelho dói")
        self.assertEqual(transient_calls, 2)

        rate_limit_calls = 0

        def rate_limited(_request, timeout):
            nonlocal rate_limit_calls
            rate_limit_calls += 1
            raise HTTPError("https://example.test", 429, "rate limit", {}, None)

        provider = OpenAIProvider(
            "unit-test-secret",
            external_data_approved=True,
            opener=rate_limited,
        )
        with self.assertRaisesRegex(AIProviderError, "limite de requisições"):
            provider.interpret("meu joelho dói")
        self.assertEqual(rate_limit_calls, 1)

    def test_config_keeps_rules_mode_as_explicit_development_default(self):
        self.assertIsNone(create_ai_provider({"AI_PROVIDER": "rules"}))
        with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
            create_ai_provider(
                {
                    "AI_PROVIDER": "openai",
                    "AI_EXTERNAL_DATA_APPROVED": True,
                    "AI_REQUEST_TIMEOUT_SECONDS": 12,
                }
            )

    def test_openai_configuration_defaults_to_current_structured_model(self):
        provider = create_ai_provider(
            {
                "AI_PROVIDER": "openai",
                "AI_EXTERNAL_DATA_APPROVED": True,
                "OPENAI_API_KEY": "unit-test-secret",
            }
        )
        self.assertEqual(provider.model, "gpt-6-luna")
        self.assertTrue(provider.endpoint.endswith("/v1/responses"))

    def test_empty_and_oversized_messages_are_rejected_before_persistence(self):
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        saved_message_count = len(conversation["mensagens"])

        for invalid_message in ("  ", "x" * 2001):
            with self.subTest(length=len(invalid_message)):
                with self.assertRaises(ServiceError) as raised:
                    service.send_message(
                        conversation["id"], invalid_message, actor
                    )
                self.assertEqual(raised.exception.status_code, 400)
                saved = repository.get_by_id("triagens", conversation["id"])
                self.assertEqual(len(saved["mensagens"]), saved_message_count)

    def test_retry_with_same_client_message_id_does_not_duplicate_chat_turn(self):
        class SyntheticProvider:
            name = "synthetic-test"
            model = "fixture"

            def __init__(self):
                self.calls = []

            def interpret(self, message, _context=None):
                self.calls.append(message)
                return CallMedAIProviderTests.valid_interpretation(
                    assistant_response="Recebi sua mensagem e vou continuar a triagem."
                )

        repository = InMemoryRepository()
        provider = SyntheticProvider()
        service = TriageService(repository, ai_provider=provider)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        client_message_id = str(uuid4())
        text = "Estou procurando acompanhamento para meu coração"

        first = service.send_message(
            conversation["id"], text, actor, client_message_id
        )
        retried = service.send_message(
            conversation["id"], text, actor, client_message_id
        )

        self.assertEqual(len(retried["mensagens"]), len(first["mensagens"]))
        self.assertEqual(provider.calls, [text])
        with self.assertRaises(ServiceError) as raised:
            service.send_message(
                conversation["id"], "mensagem diferente", actor, client_message_id
            )
        self.assertEqual(raised.exception.status_code, 409)

    def test_semantic_interpretation_adds_provenanced_fields_and_keeps_original(self):
        class SyntheticProvider:
            name = "synthetic-test"
            model = "fixture"

            def interpret(self, _message, _context=None):
                return CallMedAIProviderTests.valid_interpretation(
                    assistant_response="Entendi esse relato. Vou organizar a triagem com você.",
                    normalized_text="desconforto abdominal",
                    categories=["digestivo"],
                    body_region="abdômen",
                    duration="desde ontem",
                    circumstances="ao caminhar",
                    next_field="frequencia",
                )

        repository = InMemoryRepository()
        service = TriageService(repository, ai_provider=SyntheticProvider())
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        original = "sinto uma coisa estranha"

        updated = service.send_message(conversation["id"], original, actor)

        self.assertEqual(updated["dados"]["queixa_principal"], original)
        self.assertIn("digestivo", updated["dados"]["categorias"])
        self.assertEqual(updated["dados"]["localizacao"], "abdômen")
        self.assertEqual(updated["dados"]["duracao"], "desde ontem")
        self.assertEqual(updated["dados"]["circunstancias"], "ao caminhar")
        self.assertEqual(updated["interpretacoes"][0]["provedor"], "synthetic-test")
        self.assertFalse(
            updated["interpretacoes"][0]["confirmada_pelo_paciente"]
        )
        self.assertEqual(
            updated["mensagens"][-2]["conteudo"],
            original,
        )
        self.assertTrue(
            updated["mensagens"][-1]["conteudo"].startswith(
                "Entendi esse relato. Vou organizar a triagem com você.\n\n"
            )
        )

    def test_model_reply_uses_recent_context_and_updates_search_preference(self):
        class SyntheticProvider:
            name = "synthetic-test"
            model = "fixture"

            def __init__(self):
                self.calls = []

            def interpret(self, message, context=None):
                self.calls.append((message, context))
                return CallMedAIProviderTests.valid_interpretation(
                    assistant_response=f"Recebi sua mensagem: {message}."
                )

        repository = InMemoryRepository()
        provider = SyntheticProvider()
        service = TriageService(repository, ai_provider=provider)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)

        first = service.send_message(
            conversation["id"],
            "Estou procurando acompanhamento para meu coração",
            actor,
        )
        self.assertTrue(
            first["mensagens"][-1]["conteudo"].startswith(
                "Recebi sua mensagem: Estou procurando acompanhamento para meu coração.\n\n"
            )
        )

        second = service.send_message(
            conversation["id"], "Prefiro atendimento online", actor
        )
        self.assertEqual(second["preferencias"]["modalidade"], "online")
        self.assertTrue(
            second["mensagens"][-1]["conteudo"].startswith(
                "Recebi sua mensagem: Prefiro atendimento online.\n\n"
            )
        )
        self.assertIn("online", second["mensagens"][-1]["conteudo"])
        self.assertEqual(len(provider.calls), 2)
        recent_history = provider.calls[1][1]["historico_recente"]
        self.assertTrue(
            any(
                item["papel"] == "assistant"
                and "Recebi sua mensagem" in item["conteudo"]
                for item in recent_history
            )
        )

    def test_provider_retry_reuses_message_id_after_temporary_failure(self):
        class IntermittentProvider:
            name = "synthetic-test"
            model = "fixture"

            def __init__(self):
                self.calls = 0

            def interpret(self, _message, _context=None):
                self.calls += 1
                if self.calls == 1:
                    raise AIProviderError("Serviço indisponível para teste.")
                return CallMedAIProviderTests.valid_interpretation()

        repository = InMemoryRepository()
        provider = IntermittentProvider()
        service = TriageService(repository, ai_provider=provider)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        client_message_id = str(uuid4())

        with self.assertRaises(ServiceError) as raised:
            service.send_message(
                conversation["id"],
                "dor no joelho",
                actor,
                client_message_id,
            )
        self.assertEqual(raised.exception.status_code, 503)
        after_failure = repository.get_by_id("triagens", conversation["id"])
        self.assertFalse(
            any(
                message.get("client_message_id") == client_message_id
                for message in after_failure["mensagens"]
            )
        )

        retried = service.send_message(
            conversation["id"],
            "dor no joelho",
            actor,
            client_message_id,
        )

        self.assertEqual(provider.calls, 2)
        self.assertEqual(retried["estado"], "safety_review")
        self.assertEqual(
            sum(
                message.get("client_message_id") == client_message_id
                for message in retried["mensagens"]
            ),
            1,
        )

    def test_provider_maps_authentication_and_model_errors_without_leaking_body(self):
        cases = (
            (401, "OPENAI_API_KEY"),
            (403, "OPENAI_API_KEY"),
            (404, "OPENAI_MODEL"),
        )
        for status, expected_message in cases:
            with self.subTest(status=status):
                def rejected(_request, timeout):
                    raise HTTPError(
                        "https://api.openai.com/v1/responses",
                        status,
                        "secret-bearing provider body",
                        {},
                        None,
                    )

                provider = OpenAIProvider(
                    "unit-test-secret",
                    external_data_approved=True,
                    opener=rejected,
                )
                with self.assertRaises(AIProviderError) as raised:
                    provider.interpret("dor no joelho")
                self.assertIn(expected_message, str(raised.exception))
                self.assertNotIn("secret-bearing", str(raised.exception))

    def test_provider_timeout_returns_bounded_retryable_error(self):
        calls = 0

        def timeout(_request, timeout):
            nonlocal calls
            calls += 1
            raise TimeoutError("private transport details")

        provider = OpenAIProvider(
            "unit-test-secret",
            external_data_approved=True,
            timeout_seconds=2,
            opener=timeout,
        )
        with self.assertRaisesRegex(AIProviderError, "demorou além do limite"):
            provider.interpret("dor no joelho")
        self.assertEqual(calls, 1)

    def test_provider_rejects_unsafe_or_empty_conversational_output(self):
        with self.assertRaises(AIProviderError):
            validate_interpretation(
                self.valid_interpretation(assistant_response="<script>oi</script>")
            )
        with self.assertRaises(AIProviderError):
            validate_interpretation(self.valid_interpretation(assistant_response=" "))

    def test_external_provider_waits_for_consent_and_can_be_revoked(self):
        class SyntheticExternalProvider:
            name = "synthetic-external"
            model = "fixture"
            requires_external_consent = True

            def __init__(self):
                self.calls = []

            def interpret(self, message, _context=None):
                self.calls.append(message)
                return CallMedAIProviderTests.valid_interpretation()

        repository = InMemoryRepository()
        provider = SyntheticExternalProvider()
        service = TriageService(repository, ai_provider=provider)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)

        self.assertEqual(conversation["estado"], "consent_review")
        self.assertEqual(conversation["aguardando"], "consentimento_ia")
        self.assertEqual(
            conversation["motor_interpretacao"]["provedor"],
            "aguardando_consentimento",
        )
        self.assertEqual(provider.calls, [])
        self.assertIn("enviará", conversation["mensagens"][-1]["conteudo"])

        consent_request_id = str(uuid4())
        clarification = service.send_message(
            conversation["id"],
            "estou com dor no joelho",
            actor,
            consent_request_id,
        )
        self.assertEqual(clarification["aguardando"], "consentimento_ia")
        self.assertIsNone(clarification["dados"]["queixa_principal"])
        self.assertNotIn(
            "estou com dor no joelho",
            [message["conteudo"] for message in clarification["mensagens"]],
        )
        self.assertEqual(provider.calls, [])
        clarified_count = len(clarification["mensagens"])
        retried_clarification = service.send_message(
            conversation["id"],
            "estou com dor no joelho",
            actor,
            consent_request_id,
        )
        self.assertEqual(len(retried_clarification["mensagens"]), clarified_count)

        accepted = service.send_message(conversation["id"], "sim.", actor)
        self.assertEqual(
            accepted["consentimento_provedor_externo"]["status"], "aceito"
        )
        self.assertEqual(
            accepted["motor_interpretacao"]["provedor"], "synthetic-external"
        )
        self.assertEqual(accepted["aguardando"], "queixa_principal")
        self.assertEqual(provider.calls, [])

        updated = service.send_message(
            conversation["id"], "dor no joelho", actor
        )
        self.assertEqual(provider.calls, ["dor no joelho"])
        self.assertEqual(updated["estado"], "safety_review")

        after_safety = service.send_message(conversation["id"], "não", actor)
        self.assertEqual(after_safety["aguardando"], "duracao")
        self.assertEqual(provider.calls, ["dor no joelho", "não"])
        revoked = service.send_message(
            conversation["id"],
            "quero revogar o consentimento e interromper o envio externo",
            actor,
        )
        self.assertEqual(
            revoked["consentimento_provedor_externo"]["status"], "revogado"
        )
        self.assertEqual(
            revoked["motor_interpretacao"],
            {"provedor": "regras_locais", "modelo": None},
        )
        self.assertEqual(revoked["aguardando"], "duracao")

        continued = service.send_message(conversation["id"], "há dois dias", actor)
        self.assertEqual(provider.calls, ["dor no joelho", "não"])
        self.assertEqual(continued["interpretacoes"][-1]["provedor"], "regras_locais")

    def test_external_provider_is_never_called_after_consent_is_declined(self):
        class SyntheticExternalProvider:
            name = "synthetic-external"
            model = "fixture"
            requires_external_consent = True

            def __init__(self):
                self.calls = []

            def interpret(self, message, _context=None):
                self.calls.append(message)
                return CallMedAIProviderTests.valid_interpretation()

        repository = InMemoryRepository()
        provider = SyntheticExternalProvider()
        service = TriageService(repository, ai_provider=provider)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)

        declined = service.send_message(conversation["id"], "não.", actor)
        self.assertEqual(
            declined["consentimento_provedor_externo"]["status"], "recusado"
        )
        self.assertEqual(
            declined["motor_interpretacao"],
            {"provedor": "regras_locais", "modelo": None},
        )

        updated = service.send_message(
            conversation["id"], "dor no joelho há dois dias", actor
        )
        self.assertEqual(provider.calls, [])
        self.assertEqual(updated["interpretacoes"][-1]["provedor"], "regras_locais")
        self.assertEqual(updated["estado"], "safety_review")

    def test_original_gallbladder_conversation_handles_typo_and_uncertain_reply(self):
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)

        first = service.send_message(
            conversation["id"],
            "Estou com colicas fortes e dores na vesícula.",
            actor,
        )
        first_prompt = first["mensagens"][-1]["conteudo"]
        self.assertEqual(first["aguardando"], "safety_screen")
        self.assertIn("região da vesícula", first_prompt)
        self.assertEqual(first_prompt.count("?"), 1)
        self.assertNotIn("Responda sim ou não", first_prompt)
        self.assertIn("digestivo", first["dados"]["categorias"])

        repeated_symptom = service.send_message(
            conversation["id"], "dor na visucula", actor
        )
        self.assertEqual(repeated_symptom["estado"], "safety_review")
        self.assertEqual(repeated_symptom["aguardando"], "safety_screen")
        user_message = repeated_symptom["mensagens"][-2]
        self.assertEqual(user_message["conteudo"], "dor na visucula")
        self.assertEqual(user_message["texto_normalizado"], "dor na vesicula")
        self.assertFalse(user_message["normalizacao_confirmada_pelo_paciente"])
        self.assertNotIn("dor na visucula", repeated_symptom["dados"]["sintomas_associados"])
        self.assertNotEqual(first_prompt, repeated_symptom["mensagens"][-1]["conteudo"])

        uncertain = service.send_message(conversation["id"], "aco que sim", actor)
        self.assertEqual(uncertain["aguardando"], "safety_screen_detail")
        self.assertEqual(uncertain["estado"], "clarifying_information")
        self.assertEqual(
            uncertain["dados"]["respostas_incertas"][-1]["resposta_original"],
            "aco que sim",
        )
        self.assertIn("Qual sintoma", uncertain["mensagens"][-1]["conteudo"])
        self.assertNotEqual(
            repeated_symptom["mensagens"][-1]["conteudo"],
            uncertain["mensagens"][-1]["conteudo"],
        )

        urgent = service.send_message(
            conversation["id"], "não consigo respirar agora", actor
        )
        self.assertEqual(urgent["estado"], "urgent_referral")

    def test_new_symptom_during_safety_question_is_saved(self):
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        service.send_message(conversation["id"], "dor abdominal há 3 dias", actor)

        updated = service.send_message(
            conversation["id"], "também estou com febre", actor
        )
        self.assertIn(
            "também estou com febre",
            updated["dados"]["sintomas_associados"],
        )
        self.assertIn("respiratorio", updated["dados"]["categorias"])
        self.assertEqual(updated["aguardando"], "safety_screen")

    def test_positive_safety_answer_asks_which_signal_instead_of_auto_escalating(self):
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        service.send_message(conversation["id"], "dor abdominal", actor)

        updated = service.send_message(conversation["id"], "sim", actor)
        self.assertEqual(updated["estado"], "clarifying_information")
        self.assertEqual(updated["aguardando"], "safety_screen_detail")
        self.assertNotEqual(updated["estado"], "urgent_referral")

    def test_known_duration_is_not_asked_again(self):
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        first = service.send_message(
            conversation["id"], "dor abdominal desde uns dia", actor
        )
        self.assertIsNotNone(first["dados"]["duracao"])

        after_safety = service.send_message(conversation["id"], "não", actor)
        self.assertNotEqual(after_safety["aguardando"], "duracao")

    def test_followup_accepts_approximate_duration_and_does_not_overwrite_with_symptom(self):
        from services.triage_rules import infer_fields

        self.assertIn("duracao", infer_fields("desde uns dia"))
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        first = service.send_message(conversation["id"], "dor de cabeça", actor)
        screened = service.send_message(conversation["id"], "não", actor)
        self.assertEqual(screened["aguardando"], "duracao")

        updated = service.send_message(
            conversation["id"], "meu ouvido tá doendo", actor
        )
        self.assertEqual(updated["dados"]["duracao"], None)
        self.assertIn("meu ouvido tá doendo", updated["dados"]["sintomas_associados"])
        self.assertIn("otologico", updated["dados"]["categorias"])
        self.assertNotEqual(updated["aguardando"], "duracao")

    def test_contradictory_duration_is_clarified_before_replacing_saved_value(self):
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        first = service.send_message(
            conversation["id"], "dor abdominal há 2 dias", actor
        )
        self.assertEqual(first["dados"]["duracao"], "ha 2 dias")

        conflict = service.send_message(
            conversation["id"], "na verdade, desde ontem", actor
        )
        self.assertEqual(conflict["aguardando"], "clarificar_contradicao")
        self.assertEqual(conflict["dados"]["duracao"], "ha 2 dias")
        self.assertIn("Qual informação está correta?", conflict["mensagens"][-1]["conteudo"])

        resolved = service.send_message(
            conversation["id"], "desde ontem", actor
        )
        self.assertEqual(resolved["dados"]["duracao"], "desde ontem")
        self.assertTrue(resolved["dados"]["contradicoes"][-1]["resolvida"])

    def test_unknown_answer_is_rephrased_then_skipped_without_a_loop(self):
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        service.send_message(conversation["id"], "não sei explicar direito", actor)
        service.send_message(conversation["id"], "não", actor)
        self.assertEqual(service.get_conversation(conversation["id"], actor)["aguardando"], "localizacao")

        first_unknown = service.send_message(
            conversation["id"], "não sei explicar direito", actor
        )
        self.assertEqual(first_unknown["aguardando"], "localizacao")
        self.assertIn("consegue dizer", first_unknown["mensagens"][-1]["conteudo"])
        second_unknown = service.send_message(
            conversation["id"], "não sei", actor
        )
        self.assertNotEqual(second_unknown["aguardando"], "localizacao")

    def test_unidentified_safety_answer_does_not_repeat_indefinitely(self):
        repository = InMemoryRepository()
        service = TriageService(repository)
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        service.send_message(conversation["id"], "dor no joelho", actor)
        first = service.send_message(conversation["id"], "hmm", actor)
        self.assertEqual(first["aguardando"], "safety_screen")
        second = service.send_message(conversation["id"], "hmm", actor)
        self.assertNotEqual(second["aguardando"], "safety_screen")
        self.assertEqual(second["dados"]["verificacao_seguranca"], "nao_esclarecida")

    def test_provider_failure_preserves_saved_conversation_and_returns_service_error(self):
        class UnavailableProvider:
            name = "synthetic-test"

            def interpret(self, _message, _context=None):
                raise AIProviderError("Serviço indisponível para teste.")

        repository = InMemoryRepository()
        service = TriageService(repository, ai_provider=UnavailableProvider())
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        messages_before = len(conversation["mensagens"])

        with self.assertRaisesRegex(ServiceError, "indisponível") as raised:
            service.send_message(
                conversation["id"], "dor no joelho", actor
            )

        self.assertEqual(raised.exception.status_code, 503)
        saved = repository.get_by_id("triagens", conversation["id"])
        self.assertEqual(len(saved["mensagens"]), messages_before)
        self.assertIsNone(saved["dados"]["queixa_principal"])

    def test_model_selected_missing_field_is_used_after_safety_screen(self):
        class SyntheticProvider:
            name = "synthetic-test"
            model = "fixture"

            def interpret(self, _message, _context=None):
                return CallMedAIProviderTests.valid_interpretation(
                    next_field="frequencia"
                )

        repository = InMemoryRepository()
        service = TriageService(repository, ai_provider=SyntheticProvider())
        actor = {"id": 3, "tipo": "paciente"}
        conversation = service.create_conversation(actor)
        first = service.send_message(
            conversation["id"], "meu joelho dói", actor
        )
        self.assertEqual(first["aguardando"], "safety_screen")

        after_safety = service.send_message(
            conversation["id"], "não", actor
        )

        self.assertEqual(after_safety["aguardando"], "frequencia")


if __name__ == '__main__':
    unittest.main()
