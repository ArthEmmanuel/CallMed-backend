import argparse
import os
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from repositories.database_module import load_database_module
from werkzeug.security import generate_password_hash


def is_production():
    environment = (
        os.getenv("ENVIRONMENT")
        or os.getenv("ENV")
        or os.getenv("RAILWAY_ENVIRONMENT")
        or ""
    ).strip().casefold()
    return environment in {"production", "prod", "railway-production"}


def require_demo_environment():
    if is_production():
        raise RuntimeError("Seed fictício bloqueado em produção.")
    if os.getenv("ALLOW_DEMO_DATA", "").strip().casefold() not in {
        "true",
        "1",
        "yes",
    }:
        raise RuntimeError(
            "Defina ALLOW_DEMO_DATA=true somente em ambiente de teste ou homologação."
        )
    if not os.getenv("MONGO_URI"):
        raise RuntimeError(
            "MONGO_URI de teste/homologação é obrigatório para executar o seed."
        )


def clean_demo(database):
    demo_filter = {"isDemo": True}
    for name in (
        "usuarios",
        "pacientes",
        "medicos",
        "clinicas",
        "agendamentos",
        "notificacoes",
        "logs",
    ):
        collection = getattr(database, name)
        collection.delete_many(demo_filter)


def upsert_demo(collection, demo_code, document):
    existing = collection.find_one({"demoCode": demo_code})
    document = {**document, "isDemo": True, "dataOrigin": "demo", "demoCode": demo_code}
    if existing:
        collection.replace_one({"_id": existing["_id"]}, document)
        return existing.get("id")
    result = collection.insert_one(document)
    return document.get("id") or str(result.inserted_id)


def seed(database):
    today = date.today()
    clinics = []
    for index in range(1, 4):
        clinics.append(
            upsert_demo(
                database.clinicas,
                f"DEMO-CLI-{index:03d}",
                {
                    "id": 9000 + index,
                    "nome": f"Clínica Demonstração {index}",
                    "email": f"clinica{index}@example.test",
                    "telefone": "(00) 0000-0000",
                    "endereco": f"Endereço fictício {index}",
                    "cidade": "Recife",
                    "bairro": "Boa Viagem" if index == 1 else "Centro",
                    "status": "ativo",
                },
            )
        )

    specialties = [
        "Cardiologia",
        "Ortopedia",
        "Dermatologia",
        "Pediatria",
        "Neurologia",
        "Clínica Médica",
    ]
    doctors = []
    for index in range(1, 11):
        specialty = specialties[(index - 1) % len(specialties)]
        other_specialties = (
            ["Clínica Médica"]
            if index <= 3 and specialty != "Clínica Médica"
            else []
        )
        doctors.append(
            upsert_demo(
                database.medicos,
                f"DEMO-MED-{index:03d}",
                {
                    "id": 9100 + index,
                    "usuarioId": 9200 + index,
                    "nome": f"Profissional Demonstração {index}",
                    "email": f"profissional{index}@example.test",
                    "especialidade": specialty,
                    "especialidades": [specialty, *other_specialties],
                    "crm": f"DEMO-CRM-{index:03d}",
                    "crmValidado": False,
                    "status": "ativo",
                    "clinicaId": clinics[(index - 1) % len(clinics)],
                    "clinicaNome": f"Clínica Demonstração {(index - 1) % 3 + 1}",
                    "cidade": "Recife",
                    "bairro": "Boa Viagem" if index % 2 else "Centro",
                    "agenda": {
                        "duracaoConsultaMinutos": 30,
                        "horariosSemana": {
                            str(day): [
                                {"inicio": "08:00", "fim": "12:00"},
                                {"inicio": "14:00", "fim": "18:00"},
                            ]
                            for day in range(1, 7)
                        },
                        "bloqueios": [
                            {
                                "id": 1,
                                "data": (today + timedelta(days=7)).isoformat(),
                                "inicio": "10:00",
                                "fim": "11:00",
                                "motivo": "Bloqueio de demonstração",
                                "isDemo": True,
                            }
                        ],
                    },
                },
            )
        )
        upsert_demo(
            database.usuarios,
            f"DEMO-MED-USER-{index:03d}",
            {
                "id": 9200 + index,
                "nome": f"Profissional Demonstração {index}",
                "email": f"profissional{index}@example.test",
                "senha": generate_password_hash("123456"),
                "tipo": "clinica",
                "tipoClinica": "medico",
                "isDemo": True,
                "dataOrigin": "demo",
            },
        )

    patients = []
    for index in range(1, 21):
        patient_id = upsert_demo(
            database.pacientes,
            f"DEMO-PAC-{index:03d}",
            {
                "id": 9300 + index,
                "usuarioId": 9400 + index,
                "nome": f"Paciente Demonstração {index}",
                "email": f"paciente{index}@example.test",
                "telefone": "(00) 00000-0000",
                "status": "ativo",
            },
        )
        patients.append(patient_id)
        upsert_demo(
            database.usuarios,
            f"DEMO-PAC-USER-{index:03d}",
            {
                "id": 9400 + index,
                "nome": f"Paciente Demonstração {index}",
                "email": f"paciente{index}@example.test",
                "senha": generate_password_hash("123456"),
                "tipo": "paciente",
                "isDemo": True,
                "dataOrigin": "demo",
            },
        )

    statuses = [
        "pendente_confirmacao",
        "confirmado",
        "cancelado",
        "reagendado",
        "concluido",
    ]
    offsets = [-60, -30, -14, -7, -3, 0, 1, 3, 7, 14, 30, 60]
    hours = ["08:00", "09:30", "11:00", "14:00", "15:30", "17:00"]
    for index in range(1, 61):
        doctor_index = (index - 1) % len(doctors)
        patient_index = (index - 1) % len(patients)
        appointment_date = today + timedelta(days=offsets[(index - 1) % len(offsets)])
        doctor_id = 9100 + doctor_index + 1
        patient_id = 9300 + patient_index + 1
        status = statuses[(index - 1) % len(statuses)]
        upsert_demo(
            database.agendamentos,
            f"DEMO-AGD-{index:03d}",
            {
                "id": 9500 + index,
                "pacienteId": patient_id,
                "paciente_id": patient_id,
                "medicoId": doctor_id,
                "medico_id": doctor_id,
                "clinicaId": clinics[doctor_index % len(clinics)],
                "clinica_id": clinics[doctor_index % len(clinics)],
                "data": appointment_date.isoformat(),
                "hora": hours[(index - 1) % len(hours)],
                "status": status,
                "slotAtivo": status not in {"cancelado", "concluido"},
                "duracaoMinutos": 30,
                "modalidade": "presencial" if index % 3 else "online",
                "observacoes": "Consulta fictícia de demonstração",
            },
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args()
    require_demo_environment()
    module = load_database_module(
        mongo_uri=os.getenv("MONGO_URI"),
        db_name=os.getenv("DB_NAME", "callmed_test"),
    )
    database = module.db
    if args.clean:
        clean_demo(database)
        print("Dados de demonstração removidos.")
        return
    seed(database)
    print("Dados fictícios de demonstração atualizados ou criados.")


if __name__ == "__main__":
    main()
