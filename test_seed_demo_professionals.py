"""Tests for the production-safe demonstrative professional catalog seed."""

import json
import unittest
from datetime import date, timedelta

from services.appointment_service import AppointmentService
from scripts.seed_demo_professionals import (
    DEMO_SCOPE,
    _eligible_demo_doctors,
    _summary,
    _coverage_identity,
    apply_plan,
    build_plan,
)
from services.matchmaking_service import MatchmakingService
from services.modality import ONLINE, PRESENCIAL
from scripts.audit_demo_specialty_coverage import build_coverage_report
from services.directory_service import DirectoryService


class FakeCollection:
    def __init__(self, documents=None):
        self.documents = [
            {"_id": index + 1, **dict(item)}
            for index, item in enumerate(documents or [])
        ]
        self.next_id = len(self.documents) + 1

    def find(self, query=None, projection=None):
        return iter([dict(item) for item in self.documents])

    def find_one(self, query):
        for item in self.documents:
            if all(item.get(key) == value for key, value in query.items()):
                return dict(item)
        return None

    def count_documents(self, query):
        return len(self.documents)

    def distinct(self, field):
        return list(dict.fromkeys(
            item.get(field) for item in self.documents if item.get(field) is not None
        ))

    def insert_one(self, document):
        self.next_id += 1
        self.documents.append({"_id": self.next_id, **dict(document)})

    def replace_one(self, query, document):
        for index, item in enumerate(self.documents):
            if item.get("_id") == query.get("_id"):
                self.documents[index] = {"_id": item["_id"], **dict(document)}
                return

    def update_one(self, query, update):
        for item in self.documents:
            if all(item.get(key) == value for key, value in query.items()):
                item.update(update["$set"])
                return type("UpdateResult", (), {"matched_count": 1})()
        return type("UpdateResult", (), {"matched_count": 0})()


class FakeDatabase:
    name = "callmed"

    def __init__(self, doctors=None, clinics=None, specialties=None, availability=None):
        self.collections = {
            "medicos": FakeCollection(doctors),
            "clinicas": FakeCollection(clinics),
            "especialidades": FakeCollection(specialties),
            "disponibilidades": FakeCollection(availability),
            "agendamentos": FakeCollection(),
            "usuarios": FakeCollection(),
        }

    def __getitem__(self, name):
        return self.collections[name]


def specialty_fixtures():
    return [
        {"id": index + 1, "nome": name, "status": "ativo"}
        for index, name in enumerate(
            (
                "Clínica Médica", "Cardiologia", "Dermatologia", "Pediatria",
                "Ortopedia e Traumatologia", "Ginecologia e Obstetrícia",
                "Neurologia", "Psiquiatria", "Endocrinologia e Metabologia",
                "Oftalmologia", "Otorrinolaringologia", "Gastroenterologia",
            )
        )
    ]


class DemoProfessionalSeedTests(unittest.TestCase):
    def test_coverage_audit_counts_active_catalog_links_and_modalities(self):
        specialties = [
            {"id": "cardiology", "nome": "Cardiologia", "status": "ativo"},
            {"id": "dermatology", "nome": "Dermatologia", "status": "ativo"},
            {"id": "inactive", "nome": "Especialidade Inativa", "status": "inativo"},
        ]
        doctors = [
            {
                "id": "demo-cardio-in-person",
                "nome": "Perfil demo presencial",
                "status": "ativo",
                "isDemo": True,
                "especialidadeIds": ["cardiology"],
                "modalidades": ["PRESENCIAL"],
            },
            {
                "id": "demo-cardio-online",
                "nome": "Perfil demo online",
                "status": "ativo",
                "isDemo": True,
                "especialidade": "Cardiologia",
                "modalidades": ["ONLINE"],
            },
            {
                "id": "demo-dermatology",
                "nome": "Perfil demo multimodal",
                "status": "ativo",
                "isDemo": True,
                "especialidades": ["Dermatologia"],
                "modalidades": ["PRESENCIAL", "ONLINE"],
            },
        ]

        report = build_coverage_report(specialties, doctors, "callmed")

        self.assertEqual(report["especialidades_ativas"], 2)
        self.assertEqual(report["especialidades_com_profissionais"], 2)
        self.assertEqual(report["profissionais_demo_elegiveis"], 3)
        self.assertEqual(report["sem_profissionais"], [])
        self.assertEqual(report["sem_presencial"], [])
        self.assertEqual(report["sem_online"], [])
        self.assertEqual(report["especialidades_com_ambas_modalidades"], 2)
        matrix = {item["especialidade"]: item for item in report["matriz"]}
        self.assertEqual(matrix["Cardiologia"]["presencial"], 1)
        self.assertEqual(matrix["Cardiologia"]["online"], 1)
        self.assertEqual(matrix["Dermatologia"]["ambas"], 1)
        self.assertEqual(
            report["precisam_segundo_profissional"],
            ["Cardiologia", "Dermatologia"],
        )

    def test_coverage_audit_fails_when_an_active_specialty_has_no_doctor(self):
        report = build_coverage_report(
            [
                {"id": "cardiology", "nome": "Cardiologia", "status": "ativo"},
                {"id": "dermatology", "nome": "Dermatologia", "status": "ativo"},
            ],
            [
                {
                    "id": "demo-cardio",
                    "nome": "Perfil demo",
                    "status": "ativo",
                    "isDemo": True,
                    "especialidadeIds": ["cardiology"],
                    "modalidades": ["PRESENCIAL"],
                }
            ],
            "callmed",
        )

        self.assertFalse(report["cobertura_completa"])
        self.assertEqual(report["sem_profissionais"], ["Dermatologia"])

    def test_coverage_audit_reports_unmapped_references_without_raw_text(self):
        private_reference = "Dra. Nome Confidencial"
        report = build_coverage_report(
            [{"id": "cardiology", "nome": "Cardiologia", "status": "ativo"}],
            [
                {
                    "id": "demo-unmapped",
                    "nome": "Perfil demonstrativo",
                    "status": "ativo",
                    "isDemo": True,
                    "especialidade": private_reference,
                    "modalidades": ["PRESENCIAL"],
                }
            ],
            "callmed",
        )

        self.assertEqual(report["referencias_especialidade_nao_mapeadas"], 1)
        self.assertNotIn(private_reference, json.dumps(report, ensure_ascii=False))

    def test_matchmaking_filters_exclusive_modes_specialty_gender_location_and_clinic(self):
        specialties = specialty_fixtures()[:2]
        plan = build_plan(
            FakeDatabase(specialties=specialties),
            today=date.today(),
        )
        audit = build_coverage_report(
            specialties,
            plan["planned"]["medicos"],
            "callmed",
            plan["planned"]["disponibilidades"],
            plan["planned"]["clinicas"],
            [],
        )
        self.assertTrue(audit["cobertura_completa"])
        self.assertEqual(audit["slots_exclusivos_faltantes"], 0)
        records = {
            "medicos": plan["planned"]["medicos"],
            "clinicas": plan["planned"]["clinicas"],
            "especialidades": specialties,
            "pacientes": [{"id": 1, "nome": "Paciente de teste"}],
            "agendamentos": [],
        }

        class Repository:
            def get_all(self, collection):
                return records[collection]

        repository = Repository()
        matchmaking = MatchmakingService(
            repository,
            AppointmentService(repository),
        )
        for specialty in specialties:
            profiles = [
                item
                for item in plan["planned"]["medicos"]
                if item["especialidadeIds"] == [str(specialty["id"])]
            ]
            self.assertEqual(len(profiles), 2)
            for mode in (PRESENCIAL, ONLINE):
                expected = next(
                    item for item in profiles if item["modalidades"] == [mode]
                )
                response = matchmaking.build_response(
                    1,
                    specialty=specialty["nome"],
                    modality=mode,
                )
                self.assertEqual(
                    [item["id"] for item in response["recomendacoes"]],
                    [expected["id"]],
                )
                self.assertEqual(
                    response["recomendacoes"][0]["modalidades"],
                    [mode],
                )
                gender_response = matchmaking.build_response(
                    1,
                    specialty=specialty["nome"],
                    modality=mode,
                    gender_preference=expected["generoProfissional"],
                )
                self.assertEqual(
                    [item["id"] for item in gender_response["recomendacoes"]],
                    [expected["id"]],
                )
                location_response = matchmaking.build_response(
                    1,
                    specialty=specialty["nome"],
                    modality=mode,
                    location=expected["cidade"],
                )
                self.assertEqual(
                    [item["id"] for item in location_response["recomendacoes"]],
                    [expected["id"]],
                )
                if mode == PRESENCIAL:
                    clinic_response = matchmaking.build_response(
                        1,
                        specialty=specialty["nome"],
                        modality=mode,
                        clinic_id=expected["clinicaId"],
                    )
                    self.assertEqual(
                        [item["id"] for item in clinic_response["recomendacoes"]],
                        [expected["id"]],
                    )

                future_day = date.today() + timedelta(days=1)
                while future_day.isoweekday() == 7:
                    future_day += timedelta(days=1)
                availability_response = matchmaking.build_response(
                    1,
                    specialty=specialty["nome"],
                    modality=mode,
                    date=future_day.isoformat(),
                )
                self.assertEqual(
                    [item["id"] for item in availability_response["recomendacoes"]],
                    [expected["id"]],
                )

    def test_existing_legacy_doctors_count_as_demo_without_mutating_them(self):
        legacy = {
            "id": 101,
            "nome": "Dra. Perfil legado",
            "email": "legacy@demo.callmed.test",
            "crm": "DEMO-REG-0101",
            "status": "ativo",
            "especialidade": "Cardiologia",
        }
        self.assertEqual(len(_eligible_demo_doctors([legacy])), 1)
        self.assertNotIn("isDemo", legacy)
        self.assertNotIn("demoCode", legacy)

    def test_public_directory_hides_preserved_original_duplicate_name(self):
        source = {
            "id": 101,
            "nome": "Dra. Perfil demonstrativo 2",
            "nomeOriginalDemo": "Dra. Perfil repetido",
            "email": "legacy@demo.callmed.test",
            "status": "ativo",
            "isDemo": True,
        }

        class Repository:
            def get_all(self, collection):
                return [source]

        public = DirectoryService(Repository()).list_records(
            "medicos", {"tipo": "paciente"}
        )
        self.assertNotIn("nomeOriginalDemo", public[0])
        self.assertTrue(public[0]["isDemo"])

    def test_dynamic_plan_covers_all_27_active_specialties(self):
        names = [
            "Clínica Médica", "Cardiologia", "Dermatologia", "Pediatria",
            "Ortopedia e Traumatologia", "Ginecologia e Obstetrícia",
            "Neurologia", "Psiquiatria", "Endocrinologia e Metabologia",
            "Oftalmologia", "Otorrinolaringologia", "Gastroenterologia",
            "Acupuntura", "Alergologia e Imunologia", "Anestesiologia",
            "Angiologia", "Cirurgia Geral", "Geriatria",
            "Hematologia e Hemoterapia", "Infectologia", "Nefrologia",
            "Nutrologia", "Oncologia Clínica", "Pneumologia",
            "Reumatologia", "Urologia", "Outra",
        ]
        specialties = [
            {"id": index + 1, "nome": name, "status": "ativo"}
            for index, name in enumerate(names)
        ]
        legacy = [
            {
                "id": 100 + index,
                "nome": f"Perfil legado {index}",
                "email": f"legacy{index}@demo.callmed.test",
                "crm": f"DEMO-REG-{index:04d}",
                "status": "ativo",
                "especialidade": "Cardiologia",
                "modalidades": (
                    ["PRESENCIAL"],
                    ["ONLINE"],
                    ["PRESENCIAL", "ONLINE"],
                )[index % 3],
            }
            for index in range(1, 10)
        ]
        plan = build_plan(
            FakeDatabase(doctors=legacy, specialties=specialties),
            today=date.today(),
        )

        self.assertEqual(plan["coverage_after"]["especialidades_ativas"], 27)
        self.assertEqual(plan["coverage_after"]["especialidades_com_profissionais"], 27)
        self.assertEqual(plan["coverage_after"]["sem_profissionais"], [])
        self.assertEqual(plan["target"]["minimum_exclusive_profiles"], 54)
        self.assertEqual(plan["coverage_after"]["profissionais_elegiveis"], 63)
        self.assertEqual(len(plan["planned"]["medicos"]), 54)
        dual_specialties = sum(
            item["presencial"] > 0 and item["online"] > 0
            for item in plan["coverage_after"]["matriz"]
        )
        self.assertEqual(dual_specialties, 27)
        paired = plan["coverage_after"]["matriz"]
        self.assertEqual(len(paired), 27)
        self.assertTrue(
            all(
                item["presencial_exclusivo"] == 1
                and item["online_exclusivo"] == 1
                and not item["pares_com_ids_iguais"]
                for item in paired
            )
        )

    def test_plan_accepts_specialties_with_only_mongo_id(self):
        specialties = [
            {"nome": "Cardiologia", "status": "ativo"},
            {"nome": "Dermatologia", "status": "ativo"},
        ]
        db = FakeDatabase(specialties=specialties)
        plan = build_plan(db, today=date.today())

        self.assertEqual(plan["counts_before"]["specialties_active"], 2)
        self.assertEqual(len(plan["planned"]["medicos"]), 4)
        generated_specialty_ids = {
            str(record["especialidadeIds"][0])
            for record in plan["planned"]["medicos"]
        }
        self.assertEqual(generated_specialty_ids, {"1", "2"})
        self.assertTrue(plan["coverage_after"]["cobertura_completa"])

    def test_plan_adds_only_missing_doctors_and_never_auth_users_or_appointments(self):
        legacy = [
            {
                "id": 100 + index,
                "nome": f"Perfil legado {index}",
                "email": f"medico{index}@demo.callmed.test",
                "crm": f"DEMO-REG-{index:04d}",
                "status": "ativo",
                "especialidade": "Cardiologia",
            }
            for index in range(1, 10)
        ]
        db = FakeDatabase(doctors=legacy, specialties=specialty_fixtures())
        plan = build_plan(db, today=date.today())
        self.assertEqual(plan["counts_before"]["demo_doctors_eligible"], 9)
        self.assertEqual(len(plan["planned"]["medicos"]), 24)
        self.assertEqual(len(plan["planned"]["clinicas"]), 6)
        clinic_cnpjs = [clinic["cnpj"] for clinic in plan["planned"]["clinicas"]]
        self.assertEqual(len(set(clinic_cnpjs)), 6)
        self.assertTrue(all(cnpj.startswith("DEMO-CNPJ-CALLMED-") for cnpj in clinic_cnpjs))
        self.assertTrue(plan["planned"]["disponibilidades"])
        self.assertEqual(len(plan["planned"]["legacy_updates"]), 0)
        self.assertTrue(
            all("usuarioId" not in doctor and "userId" not in doctor
                for doctor in plan["planned"]["medicos"])
        )
        self.assertEqual(
            {doctor["dataOrigin"] for doctor in plan["planned"]["medicos"]},
            {"demo"},
        )
        self.assertEqual(
            {doctor["generoProfissional"] for doctor in plan["planned"]["medicos"]},
            {"feminino", "masculino"},
        )
        self.assertTrue(
            all(doctor["demoScope"] == DEMO_SCOPE
                for doctor in plan["planned"]["medicos"])
        )
        self.assertEqual(plan["target"]["specialties_used_by_new_doctors"], 12)
        schedule_signatures = {
            json.dumps(
                [
                    (entry["modalidade"], entry["horariosSemana"])
                    for entry in record["agenda"]["porClinica"]
                ],
                sort_keys=True,
            )
            for record in plan["planned"]["medicos"]
        }
        self.assertGreater(len(schedule_signatures), 1)
        self.assertEqual(
            {tuple(record["modalidades"]) for record in plan["planned"]["medicos"]},
            {("PRESENCIAL",), ("ONLINE",)},
        )
        self.assertEqual(db["usuarios"].documents, [])
        self.assertEqual(db["agendamentos"].documents, [])

    def test_legacy_updates_are_missing_fields_only_and_preserve_user_links(self):
        legacy = [
            {
                "id": 100 + index,
                "usuarioId": index,
                "nome": "Dra. Perfil repetido",
                "email": f"medico{index}@demo.callmed.test",
                "crm": f"DEMO-REG-{index:04d}",
                "status": "ativo",
                "especialidade": "Cardiologia",
                "telefone": "(00) 0000-0000",
            }
            for index in (1, 2)
        ]
        db = FakeDatabase(
            doctors=legacy,
            clinics=[{"id": 1, "nome": "Clínica preservada", "status": "ativo"}],
            specialties=specialty_fixtures(),
        )
        original = [dict(item) for item in db["medicos"].documents]
        plan = build_plan(db, today=date.today())
        self.assertEqual(plan["planned"]["legacy_updates"], [])
        apply_plan(db, plan)
        for item in original:
            preserved = next(
                record
                for record in db["medicos"].documents
                if record["_id"] == item["_id"]
            )
            self.assertEqual(preserved, item)

    def test_seeded_directory_exposes_all_eligible_profiles_as_unverified_demo(self):
        legacy = [
            {
                "id": index,
                "usuarioId": index,
                "nome": f"Perfil legado {index}",
                "email": f"legacy{index}@demo.callmed.test",
                "crm": f"DEMO-REG-{index:04d}",
                "status": "ativo",
                "especialidade": "Cardiologia",
            }
            for index in range(1, 10)
        ]
        db = FakeDatabase(doctors=legacy, specialties=specialty_fixtures())
        apply_plan(db, build_plan(db, today=date.today()))

        class Repository:
            def get_all(self, collection):
                return [
                    {key: value for key, value in item.items() if key != "_id"}
                    for item in db[collection].documents
                ]

        service = DirectoryService(Repository())
        doctors = service.list_records("medicos", {"tipo": "paciente"})
        clinics = service.list_records("clinicas", {"tipo": "paciente"})
        seeded = [doctor for doctor in doctors if doctor.get("demoScope") == DEMO_SCOPE]
        self.assertEqual(len(seeded), 24)
        self.assertEqual(len({doctor["id"] for doctor in doctors}), len(doctors))
        self.assertTrue(all(doctor["isDemo"] for doctor in seeded))
        self.assertTrue(all(not doctor["verificado"] for doctor in seeded))
        self.assertTrue(all("nomeOriginalDemo" not in doctor for doctor in doctors))
        self.assertEqual(sum(doctor["isDemo"] for doctor in clinics), 6)

    def test_second_application_is_idempotent_and_preserves_legacy_doctors(self):
        legacy = [
            {
                "id": index,
                "usuarioId": index,
                "nome": f"Perfil legado {index}",
                "email": f"legacy{index}@demo.callmed.test",
                "crm": f"DEMO-REG-{index:04d}",
                "status": "ativo",
                "especialidade": "Cardiologia",
            }
            for index in range(1, 10)
        ]
        db = FakeDatabase(doctors=legacy, specialties=specialty_fixtures())
        first = build_plan(db, today=date.today())
        apply_plan(db, first)
        second = build_plan(db, today=date.today())
        self.assertEqual(len(second["planned"]["medicos"]), 0)
        self.assertEqual(len(second["planned"]["clinicas"]), 0)
        second_summary = _summary(second)
        self.assertEqual(second_summary["planned"]["doctors_to_insert"], 0)
        self.assertEqual(second["counts_before"]["demo_doctors_eligible"], 33)
        self.assertEqual(second["counts_before"]["demo_doctors_complete_core"], 24)
        self.assertEqual(second["counts_before"]["duplicate_demo_doctor_names"], 0)
        before = {
            name: len(db[name].documents)
            for name in ("medicos", "clinicas", "disponibilidades")
        }
        apply_plan(db, second)
        after = {
            name: len(db[name].documents)
            for name in ("medicos", "clinicas", "disponibilidades")
        }
        self.assertEqual(after, before)

    def test_seed_does_not_overwrite_unknown_id_collision(self):
        specialty = {"id": "cardiology", "nome": "Cardiologia", "status": "ativo"}
        doctor_id, _ = _coverage_identity(specialty, "PRESENCIAL")
        db = FakeDatabase(
            doctors=[{"id": doctor_id, "nome": "Preservado"}],
            specialties=[specialty],
        )
        with self.assertRaisesRegex(RuntimeError, "Conflito de identidade"):
            build_plan(db, today=date.today())
        self.assertEqual(db["medicos"].documents[0]["nome"], "Preservado")


if __name__ == "__main__":
    unittest.main()
