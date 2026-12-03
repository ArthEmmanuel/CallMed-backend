"""Tests for the production-safe demonstrative professional catalog seed."""

import json
import unittest
from datetime import date

from scripts.seed_demo_professionals import (
    DEMO_SCOPE,
    _eligible_demo_doctors,
    _summary,
    _specialty_index,
    apply_plan,
    build_plan,
)
from scripts.audit_demo_specialty_coverage import build_coverage_report
from services.directory_service import DirectoryService


class FakeCollection:
    def __init__(self, documents=None):
        self.documents = [
            {"_id": index + 1, **dict(item)}
            for index, item in enumerate(documents or [])
        ]
        self.next_id = len(self.documents) + 1

    def find(self, query):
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
        self.assertEqual(report["precisam_segundo_profissional"], ["Dermatologia"])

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

    def test_specialties_resolve_to_existing_catalog_names_and_ids(self):
        index = _specialty_index(specialty_fixtures())
        self.assertEqual(len({record["id"] for record in index.values()}), 12)
        self.assertEqual(index["cardiologia"]["id"], 2)
        self.assertEqual(index["clinica geral"]["id"], 1)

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
            today=date(2026, 1, 1),
        )

        self.assertEqual(plan["coverage_after"]["especialidades_ativas"], 27)
        self.assertEqual(plan["coverage_after"]["especialidades_com_profissionais"], 27)
        self.assertEqual(plan["coverage_after"]["sem_profissionais"], [])
        self.assertEqual(plan["coverage_after"]["profissionais_elegiveis"], 30)
        self.assertEqual(len(plan["planned"]["medicos"]), 21)
        dual_specialties = sum(
            item["presencial"] > 0 and item["online"] > 0
            for item in plan["coverage_after"]["matriz"]
        )
        self.assertEqual(dual_specialties, 18)
        paired = [
            item
            for item in plan["coverage_after"]["matriz"]
            if item["validos"] == 2
        ]
        self.assertEqual(len(paired), 3)
        self.assertTrue(
            all(
                item["presencial"] == 1
                and item["online"] == 1
                and item["ambas"] == 0
                for item in paired
            )
        )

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
        plan = build_plan(db, today=date(2026, 1, 1))
        self.assertEqual(plan["counts_before"]["demo_doctors_eligible"], 9)
        self.assertEqual(len(plan["planned"]["medicos"]), 21)
        self.assertEqual(len(plan["planned"]["clinicas"]), 6)
        clinic_cnpjs = [clinic["cnpj"] for clinic in plan["planned"]["clinicas"]]
        self.assertEqual(len(set(clinic_cnpjs)), 6)
        self.assertTrue(all(cnpj.startswith("DEMO-CNPJ-CALLMED-") for cnpj in clinic_cnpjs))
        self.assertTrue(plan["planned"]["disponibilidades"])
        self.assertEqual(len(plan["planned"]["legacy_updates"]), 9)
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
        legacy_updates = {
            str(item["_id"]): item["fields"]
            for item in plan["planned"]["legacy_updates"]
        }
        projected = []
        for doctor in db["medicos"].documents:
            record = dict(doctor)
            record.update(legacy_updates.get(str(doctor["_id"]), {}))
            projected.append(record)
        projected.extend(plan["planned"]["medicos"])
        self.assertEqual(
            len({_record.get("nome") for _record in projected}),
            30,
        )
        schedule_signatures = {
            json.dumps(
                [
                    (entry["modalidade"], entry["horariosSemana"])
                    for entry in record["agenda"]["porClinica"]
                ],
                sort_keys=True,
            )
            for record in projected
        }
        self.assertEqual(len(schedule_signatures), 30)
        self.assertEqual(
            {tuple(record["modalidades"]) for record in plan["planned"]["medicos"]},
            {("PRESENCIAL",), ("ONLINE",), ("PRESENCIAL", "ONLINE")},
        )
        self.assertEqual(db["usuarios"].documents, [])
        self.assertNotIn("agendamentos", db.collections)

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
        plan = build_plan(db, today=date(2026, 1, 1))
        update = next(
            item for item in plan["planned"]["legacy_updates"] if item["id"] == 102
        )
        self.assertIn("nomeOriginalDemo", update["fields"])
        self.assertIn("descricao", update["fields"])
        self.assertNotIn("generoProfissional", update["fields"])
        self.assertNotIn("telefone", update["fields"])
        apply_plan(db, plan)
        updated = next(item for item in db["medicos"].documents if item["id"] == 102)
        self.assertEqual(updated["usuarioId"], 2)
        self.assertEqual(updated["telefone"], "(00) 0000-0000")
        self.assertEqual(updated["nomeOriginalDemo"], "Dra. Perfil repetido")
        self.assertIn("Perfil demonstrativo", updated["nome"])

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
        apply_plan(db, build_plan(db, today=date(2026, 1, 1)))

        class Repository:
            def get_all(self, collection):
                return [
                    {key: value for key, value in item.items() if key != "_id"}
                    for item in db[collection].documents
                ]

        service = DirectoryService(Repository())
        doctors = service.list_records("medicos", {"tipo": "paciente"})
        clinics = service.list_records("clinicas", {"tipo": "paciente"})
        self.assertEqual(len(doctors), 30)
        self.assertEqual(len({doctor["id"] for doctor in doctors}), 30)
        self.assertEqual(len({doctor["nome"] for doctor in doctors}), 30)
        self.assertTrue(all(doctor["isDemo"] for doctor in doctors))
        self.assertTrue(all(not doctor["verificado"] for doctor in doctors))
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
        first = build_plan(db, today=date(2026, 1, 1))
        apply_plan(db, first)
        second = build_plan(db, today=date(2026, 1, 1))
        self.assertEqual(len(second["planned"]["medicos"]), 0)
        self.assertEqual(len(second["planned"]["clinicas"]), 0)
        second_summary = _summary(second)
        self.assertEqual(second_summary["planned"]["doctors_to_insert"], 0)
        self.assertEqual(second["counts_before"]["demo_doctors_eligible"], 30)
        self.assertEqual(second["counts_before"]["demo_doctors_complete_core"], 30)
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
        db = FakeDatabase(
            doctors=[{"id": "demo-catalog-med-001", "nome": "Preservado"}],
            specialties=specialty_fixtures(),
        )
        with self.assertRaisesRegex(RuntimeError, "Conflito de identificador"):
            build_plan(db, today=date(2026, 1, 1))
        self.assertEqual(db["medicos"].documents[0]["nome"], "Preservado")


if __name__ == "__main__":
    unittest.main()
