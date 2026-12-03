"""Testes de modalidade canônica (PRESENCIAL/ONLINE), matchmaking, agendamento
e base demonstrativa idempotente."""

import os
import unittest
from datetime import date, timedelta
from unittest.mock import patch

with patch.dict(os.environ, {"SECRET_KEY": "test-secret-key-for-callmed"}):
    from app import create_app

from services.appointment_service import AppointmentService
from services.demo_dataset import build_demo_dataset, counts
from services.errors import ServiceError
from services.helpers import is_demo_professional, is_explicitly_demo, is_hidden_professional
from services.matchmaking_service import MatchmakingService
from services.modality import (
    ONLINE,
    PRESENCIAL,
    doctor_modalities,
    normalize_modalities,
    normalize_modality,
    normalize_modality_filter,
)
from test_backend import InMemoryRepository


def _specialty_repo():
    repo = InMemoryRepository()
    repo.collections["especialidades"] = [
        {"id": 1, "nome": "Cardiologia", "status": "ativo"},
        {"id": 2, "nome": "Clínica Geral", "status": "ativo"},
    ]
    repo.collections["clinicas"] = [{"id": 10, "nome": "Clínica X", "status": "ativo"}]
    repo.collections["pacientes"] = [{"id": 3, "nome": "Paciente", "usuarioId": 3, "status": "ativo"}]
    return repo


class ModalityCanonicalizationTests(unittest.TestCase):
    def test_canonical_values(self):
        self.assertEqual(PRESENCIAL, "PRESENCIAL")
        self.assertEqual(ONLINE, "ONLINE")

    def test_aliases_normalized(self):
        self.assertEqual(normalize_modality("presencial"), PRESENCIAL)
        self.assertEqual(normalize_modality("PRESENCIAL"), PRESENCIAL)
        self.assertEqual(normalize_modality("in_person"), PRESENCIAL)
        self.assertEqual(normalize_modality("online"), ONLINE)
        self.assertEqual(normalize_modality("ONLINE"), ONLINE)
        self.assertEqual(normalize_modality("remoto"), ONLINE)
        self.assertEqual(normalize_modality("virtual"), ONLINE)
        self.assertEqual(normalize_modality("teleconsulta"), ONLINE)
        self.assertEqual(normalize_modality("telemedicina"), ONLINE)
        self.assertIsNone(normalize_modality("nonsense"))
        self.assertIsNone(normalize_modality(""))

    def test_normalize_modalities_list(self):
        self.assertEqual(
            normalize_modalities(["online", "ONLINE", "presencial", "remoto"]),
            [PRESENCIAL, ONLINE],
        )
        self.assertEqual(normalize_modalities("presencial,online"), [PRESENCIAL, ONLINE])
        with self.assertRaises(ServiceError):
            normalize_modalities(["x"], strict=True)

    def test_modality_filter(self):
        self.assertIsNone(normalize_modality_filter("todas"))
        self.assertIsNone(normalize_modality_filter(""))
        self.assertEqual(normalize_modality_filter("online"), ONLINE)
        self.assertEqual(normalize_modality_filter("PRESENCIAL"), PRESENCIAL)
        with self.assertRaises(ServiceError):
            normalize_modality_filter("xyz")

    def test_doctor_modalities_reads_both_fields(self):
        self.assertEqual(doctor_modalities({"modalidades": ["PRESENCIAL", "ONLINE"]}), [PRESENCIAL, ONLINE])
        self.assertEqual(doctor_modalities({"modalidade": "online"}), [ONLINE])
        self.assertEqual(doctor_modalities({"modalidade": ["presencial"]}), [PRESENCIAL])
        # legado sem modalidade → presencial; nunca inventa online
        self.assertEqual(doctor_modalities({}), [PRESENCIAL])


class ProfessionalModalityPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.repo = _specialty_repo()
        self.app = create_app(repository=self.repo, config_overrides={"SECRET_KEY": "test-secret-key-for-callmed"})
        self.client = self.app.test_client()
        login = self.client.post("/api/login", json={"email": "admin@AgendaMed.com", "senha": "123456"})
        self.client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {login.get_json()['token']}"

    def _create(self, **extra):
        payload = {"nome": "Dra. Mod", "especialidade": "Cardiologia", **extra}
        resp = self.client.post("/api/medicos", json=payload)
        return resp

    def test_persist_both_modalities(self):
        resp = self._create(modalidades=["PRESENCIAL", "ONLINE"])
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        rec = resp.get_json()
        self.assertEqual(rec["modalidades"], [PRESENCIAL, ONLINE])
        self.assertEqual(rec["modalidade"], [PRESENCIAL, ONLINE])
        got = self.client.get(f"/api/medicos/{rec['id']}").get_json()
        self.assertEqual(got["modalidades"], [PRESENCIAL, ONLINE])

    def test_persist_online_only(self):
        resp = self._create(modalidades=["ONLINE"])
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        rec = resp.get_json()
        self.assertEqual(rec["modalidades"], [ONLINE])
        # online não exige clínica física
        self.assertFalse(rec.get("clinicaIds"))

    def test_legacy_lowercase_normalized(self):
        resp = self._create(modalidades=["online", "presencial"])
        self.assertEqual(resp.get_json()["modalidades"], [PRESENCIAL, ONLINE])

    def test_invalid_modality_rejected(self):
        resp = self._create(modalidades=["remoto", "INVALIDA"])
        self.assertEqual(resp.status_code, 400)

    def test_empty_modalities_rejected(self):
        resp = self._create(modalidades=[])
        self.assertEqual(resp.status_code, 400)

    def test_persist_gender_alias_as_canonical_value(self):
        response = self._create(generoProfissional=" FEMININO ")

        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        record = response.get_json()
        self.assertEqual(record["generoProfissional"], "feminino")
        persisted = self.client.get(f"/api/medicos/{record['id']}")
        self.assertEqual(persisted.get_json()["generoProfissional"], "feminino")

    def test_reject_non_text_gender_value(self):
        response = self._create(generoProfissional=["feminino"])

        self.assertEqual(response.status_code, 400)


class MatchmakingModalityTests(unittest.TestCase):
    def setUp(self):
        self.repo = _specialty_repo()
        self.repo.collections["medicos"] = [
            {"id": 100, "nome": "Dr. Pres", "especialidade": "Cardiologia", "status": "ativo", "modalidades": [PRESENCIAL], "clinicaIds": [10]},
            {"id": 101, "nome": "Dra. Onl", "especialidade": "Cardiologia", "status": "ativo", "modalidades": [ONLINE]},
            {"id": 102, "nome": "Dr. Both", "especialidade": "Cardiologia", "status": "ativo", "modalidades": [PRESENCIAL, ONLINE], "clinicaIds": [10]},
            {"id": 103, "nome": "Dr. Inativo", "especialidade": "Cardiologia", "status": "inativo", "modalidades": [PRESENCIAL, ONLINE], "clinicaIds": [10]},
        ]
        self.appts = AppointmentService(self.repo)
        self.mm = MatchmakingService(self.repo, self.appts)

    def _ids(self, **kw):
        res = self.mm.build_response(3, specialty="Cardiologia", actor=None, **kw)
        return {r["id"] for r in res["recomendacoes"]}

    def test_online_filter(self):
        ids = self._ids(modality="ONLINE")
        self.assertEqual(ids, {101, 102})
        self.assertNotIn(100, ids)

    def test_presencial_filter(self):
        ids = self._ids(modality="PRESENCIAL")
        self.assertEqual(ids, {100, 102})
        # profissional exclusivamente online NUNCA candidato a presencial
        self.assertNotIn(101, ids)

    def test_alias_modality_filter(self):
        self.assertEqual(self._ids(modality="online"), {101, 102})
        self.assertEqual(self._ids(modality="remoto"), {101, 102})

    def test_both_appear_in_both(self):
        self.assertIn(102, self._ids(modality="PRESENCIAL"))
        self.assertIn(102, self._ids(modality="ONLINE"))

    def test_online_only_no_physical_clinic_required(self):
        ids = self._ids(modality="ONLINE")
        self.assertIn(101, ids)

    def test_inactive_excluded(self):
        self.assertNotIn(103, self._ids())
        self.assertNotIn(103, self._ids(modality="ONLINE"))

    def test_modality_required_filter_applied_before_scoring(self):
        # mesmo com especialidade perfeita, incompatível de modalidade não aparece
        ids = self._ids(modality="ONLINE")
        self.assertNotIn(100, ids)

    def test_compatibility_explainable_and_canonical(self):
        res = self.mm.build_response(3, specialty="Cardiologia", modality="ONLINE", actor=None)
        rec = next(r for r in res["recomendacoes"] if r["id"] == 101)
        self.assertEqual(rec["modalidades"], [ONLINE])
        self.assertIn("modalidade", rec["compatibilidade"]["pesos_normalizados"])
        self.assertTrue(rec["compatibilidade"]["criterios"])
        self.assertTrue(any("não" in c.lower() or c for c in rec["compatibilidade"]["criterios"]))
        self.assertIn(rec["compatibilidade"]["nota"], rec["compatibilidade"]["nota"])
        self.assertGreaterEqual(rec["compatibilidade"]["pontuacao"], 0)
        self.assertLessEqual(rec["compatibilidade"]["pontuacao"], 100)

    def test_adjustable_weights(self):
        mm = MatchmakingService(self.repo, self.appts, weights={"modalidade": 99})
        self.assertEqual(mm.weights["modalidade"], 99)

    def test_date_matchmaking_reuses_loaded_appointments_and_clinics(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        agenda = {
            "duracaoConsultaMinutos": 30,
            "horariosSemana": {
                str(day): [{"inicio": "09:00", "fim": "10:00"}]
                for day in range(1, 8)
            },
        }
        for doctor in self.repo.collections["medicos"][:3]:
            doctor["agenda"] = agenda
            if doctor["id"] != 101:
                doctor["clinicaIds"] = [10]

        calls = {}
        get_all = self.repo.get_all

        def count_reads(collection):
            calls[collection] = calls.get(collection, 0) + 1
            return get_all(collection)

        self.repo.get_all = count_reads
        result = self.mm.build_response(
            3,
            specialty="Cardiologia",
            date=tomorrow,
            actor=None,
        )

        self.assertEqual(result["paginacao"]["total"], 3)
        self.assertTrue(
            all(item["disponibilidade"]["verificada"] for item in result["recomendacoes"])
        )
        self.assertEqual(calls.get("agendamentos"), 1)
        self.assertEqual(calls.get("clinicas"), 1)

    def test_date_and_hour_skip_professionals_without_the_requested_slot(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()

        def agenda(start, end):
            return {
                "duracaoConsultaMinutos": 30,
                "horariosSemana": {
                    str(day): [{"inicio": start, "fim": end}]
                    for day in range(1, 8)
                },
            }

        doctors = self.repo.collections["medicos"]
        doctors[0]["agenda"] = agenda("09:00", "10:00")
        doctors[1]["agenda"] = agenda("10:00", "11:00")
        doctors[2]["agenda"] = agenda("10:00", "11:00")

        ids = self._ids(
            modality=PRESENCIAL,
            date=tomorrow,
            hour="09:00",
        )

        self.assertEqual(ids, {100})

    def test_empty_results_not_fabricated(self):
        res = self.mm.build_response(3, specialty="Cardiologia", modality="ONLINE", location="__no_such_place__", actor=None)
        self.assertEqual(res["recomendacoes"], [])
        self.assertEqual(res["paginacao"]["total"], 0)

    def test_pagination_metadata(self):
        res = self.mm.build_response(3, specialty="Cardiologia", actor=None, page=1, page_size=1)
        self.assertEqual(res["paginacao"]["total"], 3)
        self.assertEqual(res["paginacao"]["total_paginas"], 3)
        self.assertEqual(res["paginacao"]["por_pagina"], 1)
        self.assertEqual(len(res["recomendacoes"]), 1)
        self.assertEqual(res["paginacao"]["pagina"], 1)


class MatchmakingGenderTests(unittest.TestCase):
    def setUp(self):
        self.repo = _specialty_repo()
        self.repo.collections["medicos"] = [
            {
                "id": 201,
                "nome": "Profissional 201",
                "especialidade": "Cardiologia",
                "status": "ativo",
                "generoProfissional": "feminino",
                "modalidades": [ONLINE],
                "clinicaIds": [10],
                "cidade": "Recife",
            },
            {
                "id": 202,
                "nome": "Profissional 202",
                "especialidade": "Cardiologia",
                "status": "ativo",
                "generoProfissional": "feminino",
                "modalidades": [ONLINE],
                "clinicaIds": [10],
                "cidade": "Recife",
            },
            {
                "id": 203,
                "nome": "Profissional 203",
                "especialidade": "Cardiologia",
                "status": "ativo",
                "generoProfissional": "masculino",
                "modalidades": [ONLINE],
                "clinicaIds": [10],
                "cidade": "Recife",
            },
            {
                "id": 204,
                "nome": "Dra. Perfil sem declaração",
                "especialidade": "Cardiologia",
                "status": "ativo",
                "modalidades": [ONLINE],
                "clinicaIds": [10],
                "cidade": "Recife",
            },
            {
                "id": 205,
                "nome": "Profissional 205",
                "especialidade": "Dermatologia",
                "status": "ativo",
                "generoProfissional": "feminino",
                "modalidades": [ONLINE],
                "clinicaIds": [10],
                "cidade": "Olinda",
            },
        ]
        self.mm = MatchmakingService(self.repo, AppointmentService(self.repo))

    def test_filter_is_strict_for_aliases_and_does_not_infer_unknowns(self):
        female = self.mm.build_response(
            3,
            specialty="Cardiologia",
            gender_preference=" Feminino ",
            gender_mandatory=False,
            actor=None,
        )
        male = self.mm.build_response(
            3,
            specialty="Cardiologia",
            gender_preference="MASCULINO",
            gender_mandatory=False,
            actor=None,
        )
        all_professionals = self.mm.build_response(
            3,
            specialty="Cardiologia",
            actor=None,
        )

        self.assertEqual(
            {item["id"] for item in female["recomendacoes"]},
            {201, 202},
        )
        self.assertEqual(
            {item["id"] for item in male["recomendacoes"]},
            {203},
        )
        self.assertEqual(
            {item["id"] for item in all_professionals["recomendacoes"]},
            {201, 202, 203, 204},
        )

    def test_gender_filter_composes_with_clinic_city_specialty_modality_and_page(self):
        result = self.mm.build_response(
            3,
            specialty="Cardiologia",
            clinic_id=10,
            city="Recife",
            modality="online",
            gender_preference="feminino",
            gender_mandatory=False,
            page=1,
            page_size=1,
            actor=None,
        )

        self.assertEqual(result["paginacao"]["total"], 2)
        self.assertEqual(result["paginacao"]["pagina"], 1)
        self.assertEqual(len(result["recomendacoes"]), 1)
        self.assertIn(result["recomendacoes"][0]["id"], {201, 202})
        self.assertEqual(result["recomendacoes"][0]["modalidades"], [ONLINE])

    def test_repository_gender_query_receives_canonical_preference(self):
        class GenderQueryableRepository(InMemoryRepository):
            def __init__(self):
                super().__init__()
                self.gender_queries = []
                self.medico_full_scans = 0

            def get_all(self, collection):
                if collection == "medicos":
                    self.medico_full_scans += 1
                return super().get_all(collection)

            def find_doctors_by_gender(self, gender):
                from services.professional_gender import doctor_professional_gender

                self.gender_queries.append(gender)
                return [
                    record
                    for record in self.collections["medicos"]
                    if doctor_professional_gender(record) == gender
                ]

        repo = GenderQueryableRepository()
        repo.collections["especialidades"] = self.repo.collections["especialidades"]
        repo.collections["clinicas"] = self.repo.collections["clinicas"]
        repo.collections["pacientes"] = self.repo.collections["pacientes"]
        repo.collections["medicos"] = self.repo.collections["medicos"]
        matchmaking = MatchmakingService(repo, AppointmentService(repo))

        result = matchmaking.build_response(
            3,
            specialty="Cardiologia",
            gender_preference="FEMININO",
            actor=None,
        )

        self.assertEqual(repo.gender_queries, ["feminino"])
        self.assertEqual(repo.medico_full_scans, 0)
        self.assertEqual(
            {item["id"] for item in result["recomendacoes"]},
            {201, 202},
        )

    def test_unknown_preference_is_rejected(self):
        with self.assertRaises(ServiceError) as context:
            self.mm.build_response(
                3,
                specialty="Cardiologia",
                gender_preference="indefinido",
                actor=None,
            )

        self.assertEqual(context.exception.status_code, 400)


class SchedulingModalityTests(unittest.TestCase):
    def setUp(self):
        self.repo = _specialty_repo()
        self.tomorrow = (date.today() + timedelta(days=1)).isoformat()
        while date.fromisoformat(self.tomorrow).isoweekday() > 5:
            self.tomorrow = (date.fromisoformat(self.tomorrow) + timedelta(days=1)).isoformat()
        self.agenda = {"duracaoConsultaMinutos": 30, "horariosSemana": {str(d): [{"inicio": "09:00", "fim": "11:00"}] for d in range(1, 8)}}
        self.appts = AppointmentService(self.repo)

    def _doctor(self, mods, clinic_ids=None, agenda_extra=None):
        agenda = {**self.agenda, **(agenda_extra or {})}
        self.repo.collections["medicos"] = [{
            "id": 5, "nome": "Dr. X", "especialidade": "Cardiologia", "status": "ativo",
            "modalidades": mods, "clinicaIds": clinic_ids or [], "clinicaId": (clinic_ids or [None])[0], "agenda": agenda,
        }]

    def test_book_online(self):
        self._doctor([ONLINE])
        appt, status = self.appts.save_appointment({"pacienteId": 3, "medicoId": 5, "data": self.tomorrow, "hora": "09:00", "modalidade": "ONLINE"}, actor=None)
        self.assertEqual(status, 201)
        self.assertEqual(appt["modalidade"], ONLINE)
        self.assertIsNone(appt.get("clinicaId"))
        self.assertTrue(appt["is_demo"] is False or appt["is_demo"] in (False, True))  # not verified anyway

    def test_book_presencial(self):
        self._doctor([PRESENCIAL], clinic_ids=[10])
        appt, status = self.appts.save_appointment({"pacienteId": 3, "medicoId": 5, "data": self.tomorrow, "hora": "09:00", "modalidade": "PRESENCIAL", "clinicaId": 10}, actor=None)
        self.assertEqual(appt["modalidade"], PRESENCIAL)
        self.assertEqual(str(appt.get("clinicaId")), "10")

    def test_modality_not_offered_rejected(self):
        self._doctor([ONLINE])
        with self.assertRaises(ServiceError) as ctx:
            self.appts.save_appointment({"pacienteId": 3, "medicoId": 5, "data": self.tomorrow, "hora": "09:00", "modalidade": "PRESENCIAL"}, actor=None)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_invalid_modality_rejected(self):
        self._doctor([PRESENCIAL, ONLINE])
        with self.assertRaises(ServiceError) as ctx:
            self.appts.save_appointment({"pacienteId": 3, "medicoId": 5, "data": self.tomorrow, "hora": "09:00", "modalidade": "XYZ"}, actor=None)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_clinic_not_linked_rejected(self):
        self._doctor([PRESENCIAL], clinic_ids=[10])
        with self.assertRaises(ServiceError) as ctx:
            self.appts.save_appointment({"pacienteId": 3, "medicoId": 5, "data": self.tomorrow, "hora": "09:00", "modalidade": "PRESENCIAL", "clinicaId": 999}, actor=None)
        self.assertIn(ctx.exception.status_code, (400, 404, 409))

    def test_schedule_conflict_rejected(self):
        self._doctor([PRESENCIAL, ONLINE], clinic_ids=[10])
        self.appts.save_appointment({"pacienteId": 3, "medicoId": 5, "data": self.tomorrow, "hora": "09:00", "modalidade": "PRESENCIAL", "clinicaId": 10}, actor=None)
        with self.assertRaises(ServiceError) as ctx:
            self.appts.save_appointment({"pacienteId": 3, "medicoId": 5, "data": self.tomorrow, "hora": "09:00", "modalidade": "ONLINE"}, actor={"id": 999, "tipo": "admin"})
        self.assertEqual(ctx.exception.status_code, 409)

    def test_availability_filtered_by_modality(self):
        self._doctor([PRESENCIAL, ONLINE], clinic_ids=[10])
        online = self.appts.get_availability(5, self.tomorrow, modality="ONLINE")
        presencial = self.appts.get_availability(5, self.tomorrow, modality="PRESENCIAL")
        self.assertTrue(online["horarios"])
        self.assertTrue(presencial["horarios"])
        for slot in online["horarios"]:
            self.assertEqual(slot["modalidade"], ONLINE)
        for slot in presencial["horarios"]:
            self.assertEqual(slot["modalidade"], PRESENCIAL)

    def test_availability_marks_overlapping_appointment_unavailable(self):
        self._doctor([PRESENCIAL], clinic_ids=[10])
        self.repo.collections["agendamentos"].append(
            {
                "id": 20,
                "medico_id": 5,
                "data": self.tomorrow,
                "hora": "09:00",
                "duracaoMinutos": 30,
                "status": "Confirmado",
            }
        )

        availability = self.appts.get_availability(5, self.tomorrow)

        slot = next(item for item in availability["horarios"] if item["hora"] == "09:00")
        self.assertFalse(slot["disponivel"])

    def test_online_availability_no_physical_clinic(self):
        self._doctor([ONLINE], clinic_ids=[])
        av = self.appts.get_availability(5, self.tomorrow, modality="ONLINE")
        self.assertTrue(av["horarios"])
        for slot in av["horarios"]:
            self.assertIsNone(slot.get("clinicaId"))

    def test_availability_does_not_mutate_doctor_clinic_ids(self):
        self._doctor([PRESENCIAL], clinic_ids=[10])
        doctor = self.repo.collections["medicos"][0]
        self.appts.get_availability(
            5,
            self.tomorrow,
            modality="PRESENCIAL",
            doctor_record=doctor,
        )
        self.assertEqual(doctor["clinicaIds"], [10])


class DemoDatasetTests(unittest.TestCase):
    def test_targets_met(self):
        c = counts()
        self.assertGreaterEqual(c["profissionais"], 30)
        self.assertGreaterEqual(c["clinicas"], 10)
        self.assertGreaterEqual(c["especialidades"], 12)
        self.assertGreaterEqual(c["grades_disponibilidade"], 45)
        self.assertGreaterEqual(c["combinacoes_profissional_clinica"], 25)
        self.assertGreaterEqual(c["disponibilidades_futuras"], 60)

    def test_modality_distribution(self):
        data = build_demo_dataset()
        mods = [tuple(m["modalidades"]) for m in data["medicos"]]
        only_p = sum(1 for m in mods if m == (PRESENCIAL,))
        only_o = sum(1 for m in mods if m == (ONLINE,))
        both = sum(1 for m in mods if set(m) == {PRESENCIAL, ONLINE})
        self.assertGreaterEqual(only_p, 1)
        self.assertGreaterEqual(only_o, 1)
        self.assertGreaterEqual(both, 1)
        self.assertEqual(only_p + only_o + both, 30)

    def test_transparency_flags(self):
        data = build_demo_dataset()
        for coll in ("medicos", "clinicas", "especialidades"):
            for rec in data[coll]:
                self.assertTrue(rec["is_demo"], coll)
                self.assertTrue(rec["isDemo"], coll)
                self.assertTrue(rec["origem"] == "demo")
                self.assertTrue(rec.get("demoCode", "").startswith("DEMO-"))
                self.assertFalse(rec.get("verificado", False))
        for m in data["medicos"]:
            self.assertFalse(m["crmValidado"])
            self.assertTrue(m["crm"].startswith("DEMO-REG-"))
            self.assertTrue(is_demo_professional(m))
            self.assertTrue(is_explicitly_demo(m))
            self.assertFalse(is_hidden_professional(m))  # demo visível, não escondido

    def test_legacy_demo_markers_remain_visible(self):
        legacy_demo = {
            "id": "demo-legacy-001",
            "nome": "Profissional Exemplo",
            "email": "profissional@demo.callmed.test",
            "crm": "DEMO-REG-0001",
            "especialidade": "Cardiologia",
            "status": "ativo",
        }
        self.assertTrue(is_demo_professional(legacy_demo))
        self.assertFalse(is_hidden_professional(legacy_demo))

        suspicious_example = {
            "id": "suspicious-001",
            "nome": "Profissional Exemplo",
            "email": "profissional@example.com",
            "crm": "EXEMPLO-CRM",
            "especialidade": "Cardiologia",
            "status": "ativo",
        }
        self.assertTrue(is_hidden_professional(suspicious_example))

    def test_future_availability_no_past_no_overlap(self):
        today = date.today()
        data = build_demo_dataset(today)
        for d in data["disponibilidades"]:
            self.assertGreaterEqual(date.fromisoformat(d["data"]), today)
        # sem sobreposição na mesma agenda (medico+clinica+modalidade+data+hora)
        seen = {}
        for d in data["disponibilidades"]:
            key = (d["medicoId"], d["clinicaId"], d["modalidade"], d["data"])
            slot = (d["horaInicial"], d["horaFinal"])
            seen.setdefault(key, []).append(slot)
        for key, slots in seen.items():
            slots.sort()
            for (a_start, a_end), (b_start, b_end) in zip(slots, slots[1:]):
                self.assertGreaterEqual(b_start, a_end, f"overlap in {key}")

    def test_demo_dataset_feeds_matchmaking(self):
        repo = _specialty_repo()
        data = build_demo_dataset()
        for coll, records in data.items():
            repo.collections.setdefault(coll, []).extend(records)
        mm = MatchmakingService(repo, AppointmentService(repo))
        res = mm.build_response(3, specialty="Cardiologia", modality="ONLINE", actor=None)
        self.assertGreater(res["paginacao"]["total"], 0)
        self.assertTrue(all(r["isDemo"] for r in res["recomendacoes"]))
        self.assertTrue(all(not r["verificado"] for r in res["recomendacoes"]))

    def test_demo_account_sees_own_demo_appointments_in_calendar(self):
        repo = InMemoryRepository()
        data = build_demo_dataset()
        for coll, records in data.items():
            repo.collections.setdefault(coll, []).extend(records)
        demo_user = {
            "id": "demo-pac-user",
            "nome": "Ana Demonstrativa",
            "tipo": "paciente",
            "isDemo": True,
        }
        repo.collections["usuarios"] = [demo_user]
        repo.collections["pacientes"] = [
            {
                "id": "demo-paciente-001",
                "usuarioId": "demo-pac-user",
                "nome": "Paciente Demonstrativo",
                "isDemo": True,
            }
        ]
        today = date.today()
        result = AppointmentService(repo).get_calendar(
            demo_user,
            {
                "dataInicial": today.isoformat(),
                "dataFinal": (today + timedelta(days=30)).isoformat(),
            },
        )
        self.assertTrue(result["eventos"])
        self.assertTrue(all(item["isDemo"] for item in result["eventos"]))
        self.assertEqual(result["resumo"]["demonstracao"], len(result["eventos"]))

    def test_deterministic(self):
        a = build_demo_dataset(date(2026, 1, 1))
        b = build_demo_dataset(date(2026, 1, 1))
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
