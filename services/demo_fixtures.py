"""Conjunto determinístico de dados fictícios para demonstração e testes.

Todos os registros são marcados como demonstração e usam domínios ``.test``,
CRM fictício e telefones inválidos. O conjunto é compartilhado pelo seed MongoDB
(``scripts/seed_demo_agenda.py``) e pelo backend isolado em memória
(``scripts/e2e_server.py``), evitando duas definições divergentes.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

DEMO_PASSWORD = "123456"
DEMO_SCOPE = "callmed-local-demo-v1"
SEED_VERSION = 1

DEMO_COLLECTIONS = (
    "usuarios",
    "clinicas",
    "especialidades",
    "medicos",
    "pacientes",
    "agendamentos",
    "notificacoes",
    "logs",
    "triagens",
)


def _stamp(code: str, record: dict) -> dict:
    # ``isDemo`` é intencionalmente omitido: o backend usa esse marcador para
    # ocultar registros e impedir agendamentos. Os registros fictícios precisam
    # ser operacionais em testes e são identificados apenas por metadados
    # (``dataOrigin``, ``demoCode``, ``demoScope``, ``seedVersion``), que não
    # alteram as regras de negócio.
    return {
        **record,
        "dataOrigin": "demo",
        "demoCode": code,
        "demoScope": DEMO_SCOPE,
        "seedVersion": SEED_VERSION,
    }


def _password_hash() -> str:
    return generate_password_hash(DEMO_PASSWORD)


def build_demo_fixtures(today: date | None = None) -> dict[str, list[dict]]:
    """Cria registros fictícios relacionados, sem depender de banco ou ambiente."""
    reference_day = today or date.today()
    now = datetime(
        reference_day.year,
        reference_day.month,
        reference_day.day,
        12,
        0,
        tzinfo=timezone.utc,
    ).isoformat()
    password = _password_hash()
    fixtures: dict[str, list[dict]] = {name: [] for name in DEMO_COLLECTIONS}

    admin_ids = (9701, 9702)
    doctor_ids = tuple(9610 + index for index in range(4))
    doctor_user_ids = tuple(9710 + index for index in range(4))
    patient_ids = tuple(9620 + index for index in range(6))
    patient_user_ids = tuple(9720 + index for index in range(6))
    clinic_ids = tuple(9601 + index for index in range(3))
    specialty_ids = tuple(9501 + index for index in range(4))

    for index, user_id in enumerate(admin_ids, start=1):
        fixtures["usuarios"].append(
            _stamp(
                f"DEMO-ADM-USER-{index:03d}",
                {
                    "id": user_id,
                    "nome": f"Administradora Fictícia {index}",
                    "email": f"admin.qa{index}@callmed.test",
                    "senha": password,
                    "tipo": "admin",
                    "papel": "admin",
                    "status": "ativo",
                    "telefone": "(00) 0000-0000",
                },
            )
        )

    clinic_names = (
        "Clínica Aurora Fictícia",
        "Clínica Boreal Fictícia",
        "Clínica Coral Fictícia",
    )
    for index, (clinic_id, clinic_name) in enumerate(
        zip(clinic_ids, clinic_names), start=1
    ):
        fixtures["clinicas"].append(
            _stamp(
                f"DEMO-CLI-{index:03d}",
                {
                    "id": clinic_id,
                    "nome": clinic_name,
                    "email": f"clinica.qa{index}@callmed.test",
                    "telefone": "(00) 0000-0000",
                    "endereco": f"Rua Fictícia {index}, nº 100",
                    "cidade": "Recife",
                    "bairro": ("Boa Viagem", "Centro", "Pina")[index - 1],
                    "status": "ativo",
                },
            )
        )

    specialties = (
        "Cardiologia Fictícia",
        "Clínica Geral Fictícia",
        "Dermatologia Fictícia",
        "Ortopedia Fictícia",
    )
    for index, (specialty_id, specialty_name) in enumerate(
        zip(specialty_ids, specialties), start=1
    ):
        fixtures["especialidades"].append(
            _stamp(
                f"DEMO-ESP-{index:03d}",
                {
                    "id": specialty_id,
                    "nome": specialty_name,
                    "status": "ativo",
                },
            )
        )

    doctors = (
        ("Dra. Carla Andrade", specialties[0], "0001", "Clínica Aurora Fictícia"),
        ("Dr. Rafael Nunes", specialties[1], "0002", "Clínica Boreal Fictícia"),
        ("Dra. Beatriz Rocha", specialties[2], "0003", "Clínica Coral Fictícia"),
        ("Dr. Lucas Prado", specialties[3], "0004", "Clínica Aurora Fictícia"),
    )
    for index, (name, specialty, crm_suffix, clinic_name) in enumerate(
        doctors, start=1
    ):
        doctor_id = doctor_ids[index - 1]
        user_id = doctor_user_ids[index - 1]
        fixtures["usuarios"].append(
            _stamp(
                f"DEMO-MED-USER-{index:03d}",
                {
                    "id": user_id,
                    "nome": name,
                    "email": f"medico.qa{index}@callmed.test",
                    "senha": password,
                    "tipo": "medico",
                    "papel": "medico",
                    "status": "ativo",
                    "telefone": "(00) 0000-0000",
                },
            )
        )
        fixtures["medicos"].append(
            _stamp(
                f"DEMO-MED-{index:03d}",
                {
                    "id": doctor_id,
                    "usuarioId": user_id,
                    "nome": name,
                    "email": f"medico.qa{index}@callmed.test",
                    "especialidade": specialty,
                    "especialidades": [specialty],
                    "crm": f"CRM-PE-{crm_suffix}",
                    "crmValidado": False,
                    "status": "ativo",
                    "clinicaId": clinic_ids[(index - 1) % len(clinic_ids)],
                    "clinicaIds": [clinic_ids[(index - 1) % len(clinic_ids)]],
                    "clinicaNome": clinic_name,
                    "cidade": "Recife",
                    "bairro": ("Boa Viagem", "Centro", "Pina")[(index - 1) % 3],
                    "descricao": "Perfil fictício criado apenas para demonstração.",
                    "telefone": "(00) 0000-0000",
                    "agenda": {
                        "duracaoConsultaMinutos": 30,
                        "fusoHorario": "America/Sao_Paulo",
                        "horariosSemana": {
                            str(day): [
                                {"inicio": "08:00", "fim": "12:00"},
                                {"inicio": "14:00", "fim": "18:00"},
                            ]
                            for day in range(1, 7)
                        },
                        "bloqueios": [
                            {
                                "id": index,
                                "data": (reference_day + timedelta(days=7)).isoformat(),
                                "inicio": "10:00",
                                "fim": "11:00",
                                "motivo": "Bloqueio fictício de demonstração",
                            }
                        ],
                    },
                },
            )
        )

    for index in range(1, 7):
        patient_id = patient_ids[index - 1]
        user_id = patient_user_ids[index - 1]
        fixtures["usuarios"].append(
            _stamp(
                f"DEMO-PAC-USER-{index:03d}",
                {
                    "id": user_id,
                    "nome": f"Paciente Fictícia {index}",
                    "email": f"paciente.qa{index}@callmed.test",
                    "senha": password,
                    "tipo": "paciente",
                    "papel": "paciente",
                    "status": "ativo",
                    "telefone": "(00) 00000-0000",
                },
            )
        )
        fixtures["pacientes"].append(
            _stamp(
                f"DEMO-PAC-{index:03d}",
                {
                    "id": patient_id,
                    "usuarioId": user_id,
                    "nome": f"Paciente Fictícia {index}",
                    "email": f"paciente.qa{index}@callmed.test",
                    "telefone": "(00) 00000-0000",
                    "dataNascimento": "1990-01-01",
                    "data_nascimento": "1990-01-01",
                    "status": "ativo",
                },
            )
        )

    statuses = (
        "pendente_confirmacao",
        "confirmado",
        "reagendado",
        "concluido",
        "cancelado",
        "recusado",
    )
    date_offsets = (-30, -14, -7, -1, 1, 2, 3, 5, 7, 10, 14, 21)
    hours = ("08:00", "09:30", "11:00", "14:00", "15:30", "17:00")
    notification_id = 9800
    log_id = 9900

    for index in range(1, 13):
        appointment_id = 9630 + index
        doctor_index = (index - 1) % len(doctor_ids)
        patient_index = (index - 1) % len(patient_ids)
        doctor_id = doctor_ids[doctor_index]
        patient_id = patient_ids[patient_index]
        specialty = specialties[doctor_index]
        appointment_date = (reference_day + timedelta(days=date_offsets[index - 1])).isoformat()
        hour = hours[(index - 1) % len(hours)]
        status = statuses[(index - 1) % len(statuses)]
        active = status in {"pendente_confirmacao", "confirmado", "reagendado"}

        fixtures["agendamentos"].append(
            _stamp(
                f"DEMO-AGD-{index:03d}",
                {
                    "id": appointment_id,
                    "pacienteId": patient_id,
                    "paciente_id": patient_id,
                    "pacienteNome": f"Paciente Fictícia {patient_index + 1}",
                    "medicoId": doctor_id,
                    "medico_id": doctor_id,
                    "medicoNome": doctors[doctor_index][0],
                    "clinicaId": clinic_ids[doctor_index % len(clinic_ids)],
                    "clinica_id": clinic_ids[doctor_index % len(clinic_ids)],
                    "especialidade": specialty,
                    "data": appointment_date,
                    "hora": hour,
                    "status": status,
                    "slotAtivo": active,
                    "duracaoMinutos": 30,
                    "modalidade": "presencial" if index % 3 else "online",
                    "observacoes": "Consulta fictícia de demonstração",
                    "criadoEm": now,
                    "atualizadoEm": now,
                },
            )
        )

        status_titles = {
            "pendente_confirmacao": "Solicitação pendente",
            "confirmado": "Consulta confirmada",
            "confirmada": "Consulta confirmada",
            "reagendado": "Consulta reagendada",
            "reagendada": "Consulta reagendada",
            "concluido": "Consulta concluída",
            "concluida": "Consulta concluída",
            "cancelado": "Consulta cancelada",
            "cancelada": "Consulta cancelada",
            "recusado": "Solicitação recusada",
            "recusada": "Solicitação recusada",
        }
        display_status = status_titles.get(status, "Consulta agendada")
        recipients = (
            (patient_user_ids[patient_index], "paciente", display_status),
            (doctor_user_ids[doctor_index], "agenda", f"Agenda: {display_status}"),
        )
        for recipient_id, category, title in recipients:
            notification_id += 1
            fixtures["notificacoes"].append(
                _stamp(
                    f"DEMO-NOT-{notification_id:04d}",
                    {
                        "id": notification_id,
                        "usuarioId": recipient_id,
                        "tipo": category,
                        "categoria": category,
                        "titulo": title,
                        "mensagem": (
                            f"Registro fictício de demonstração referente à consulta "
                            f"de {appointment_date} às {hour}."
                        ),
                        "referenciaTipo": "agendamento",
                        "referenciaId": appointment_id,
                        "lida": index % 2 == 0,
                        "lidaEm": now if index % 2 == 0 else None,
                        "criadoEm": now,
                        "idempotenciaChave": (
                            f"demo:notificacao:{appointment_id}:{recipient_id}"
                        ),
                    },
                )
            )

        log_id += 1
        fixtures["logs"].append(
            _stamp(
                f"DEMO-LOG-{log_id:04d}",
                {
                    "id": log_id,
                    "paciente_id": patient_id,
                    "pacienteId": patient_id,
                    "medico_id": doctor_id,
                    "medicoId": doctor_id,
                    "data": appointment_date,
                    "descricao": f"Histórico fictício de demonstração ({status}).",
                    "acao": status,
                    "entidadeTipo": "agendamento",
                    "entidadeId": appointment_id,
                    "criadoEm": now,
                },
            )
        )

    fixtures["triagens"].append(
        _stamp(
            "DEMO-TRI-001",
            {
                "id": "demo-triagem-001",
                "usuarioId": patient_user_ids[0],
                "pacienteId": patient_ids[0],
                "status": "concluida",
                "estado": "concluida",
                "aguardando": None,
                "dados": {
                    "queixa_principal": "Dor de cabeça leve relatada como exemplo fictício.",
                    "categorias": ["geral"],
                    "intensidade": "leve",
                    "confirmacao_resumo": True,
                },
                "preferencias": {
                    "especialidade": specialties[1],
                    "cidade": "Recife",
                    "modalidade": "presencial",
                },
                "mensagens": [
                    {
                        "papel": "assistant",
                        "conteudo": "Esta é uma conversa fictícia de demonstração.",
                        "criadoEm": now,
                    },
                    {
                        "papel": "user",
                        "conteudo": "Dor de cabeça leve, apenas para teste.",
                        "criadoEm": now,
                    },
                ],
                "motor_interpretacao": {"provedor": "regras_locais"},
                "criadoEm": now,
                "atualizadoEm": now,
            },
        )
    )

    return fixtures


def seed_in_memory(repository, today: date | None = None) -> dict[str, int]:
    """Insere o conjunto fictício em um repositório em memória, sem duplicatas."""
    fixtures = build_demo_fixtures(today)
    inserted = {name: 0 for name in DEMO_COLLECTIONS}

    for collection, records in fixtures.items():
        for record in records:
            existing = repository.find_by_field(
                collection, "demoCode", record["demoCode"]
            )
            if existing is not None:
                continue
            conflicting = repository.find_by_field(collection, "id", record["id"])
            if conflicting is not None and conflicting.get("dataOrigin") != "demo":
                raise RuntimeError(
                    f"ID {record['id']} em {collection} pertence a registro não fictício."
                )
            repository.insert(collection, record)
            inserted[collection] += 1

    return inserted
