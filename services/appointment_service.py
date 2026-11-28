import re
from datetime import datetime, timezone
from datetime import date as calendar_date
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pymongo.errors import DuplicateKeyError

from repositories.data_repository import DataRepository
from services.authorization import is_admin, user_role
from services.errors import ServiceError
from services.helpers import (
    as_id,
    is_demo_professional,
    normalize_appointment,
    normalize_text,
    owns_profile,
)


TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
INACTIVE_APPOINTMENT_STATUSES = {
    "cancelado",
    "cancelada",
    "cancelled",
    "concluido",
    "concluida",
    "completed",
    "excluido",
    "excluida",
}


class AppointmentService:
    def __init__(self, repository: DataRepository):
        self.repository = repository

    def get_calendar(self, actor, filters=None):
        filters = filters if isinstance(filters, dict) else {}
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        role = user_role(actor)
        records = self.repository.get_all("agendamentos")

        allowed_doctor_id = None
        allowed_patient_id = None
        if role == "medico":
            doctor = next(
                (
                    item
                    for item in self.repository.get_all("medicos")
                    if str(item.get("usuarioId", item.get("id")))
                    == str(actor.get("id"))
                ),
                None,
            )
            if doctor is None:
                raise ServiceError("Perfil profissional não encontrado", 404)
            allowed_doctor_id = as_id(doctor.get("id"))
            records = [
                record
                for record in records
                if str(as_id(record.get("medicoId", record.get("medico_id"))))
                == str(allowed_doctor_id)
            ]
        elif role == "paciente":
            patient = next(
                (
                    item
                    for item in self.repository.get_all("pacientes")
                    if str(item.get("usuarioId")) == str(actor.get("id"))
                ),
                None,
            )
            if patient is None:
                raise ServiceError("Perfil de paciente não encontrado", 404)
            allowed_patient_id = as_id(patient.get("id"))
            records = [
                record
                for record in records
                if str(as_id(record.get("pacienteId", record.get("paciente_id"))))
                == str(allowed_patient_id)
            ]
        elif not is_admin(actor):
            raise ServiceError("Acesso não autorizado", 403)

        data_from = str(
            filters.get("dataInicial")
            or filters.get("from")
            or ""
        ).strip()
        data_to = str(
            filters.get("dataFinal")
            or filters.get("to")
            or ""
        ).strip()
        doctor_filter = filters.get("medicoId", filters.get("doctorId"))
        clinic_filter = filters.get("clinicaId", filters.get("clinicId"))
        status_filter = str(filters.get("status") or "").strip().casefold()
        specialty_filter = str(filters.get("especialidade") or "").strip()
        modality_filter = str(filters.get("modalidade") or "").strip().casefold()
        include_demo = str(filters.get("incluirDemonstracao", "false")).lower() in {
            "true",
            "1",
            "yes",
        }

        doctors_by_id = {
            str(as_id(item.get("id"))): item
            for item in self.repository.get_all("medicos")
        }
        clinics_by_id = {
            str(as_id(item.get("id"))): item
            for item in self.repository.get_all("clinicas")
        }
        patients_by_id = {
            str(as_id(item.get("id"))): item
            for item in self.repository.get_all("pacientes")
        }

        events = []
        for record in records:
            is_demo = (
                record.get("isDemo") is True
                or str(record.get("dataOrigin", "")).casefold() == "demo"
            )
            if is_demo and not include_demo:
                continue
            if doctor_filter and str(
                as_id(record.get("medicoId", record.get("medico_id")))
            ) != str(as_id(doctor_filter)):
                continue
            if clinic_filter and str(
                as_id(record.get("clinicaId", record.get("clinica_id")))
            ) != str(as_id(clinic_filter)):
                continue
            appointment_date = str(record.get("data", "")).strip()
            if data_from and appointment_date < data_from:
                continue
            if data_to and appointment_date > data_to:
                continue
            status = str(record.get("status", "pendente_confirmacao")).casefold()
            if status_filter and status != status_filter:
                continue

            doctor_id = as_id(record.get("medicoId", record.get("medico_id")))
            doctor = doctors_by_id.get(str(doctor_id), {})
            patient_id = as_id(record.get("pacienteId", record.get("paciente_id")))
            patient = patients_by_id.get(str(patient_id), {})
            clinic_id = as_id(record.get("clinicaId", record.get("clinica_id")))
            clinic = clinics_by_id.get(str(clinic_id), {})
            specialty = (
                record.get("medicoEspecialidade")
                or doctor.get("especialidade")
                or ""
            )
            modality = str(record.get("modalidade", "presencial")).casefold()
            if specialty_filter and normalize_text(specialty) != normalize_text(specialty_filter):
                continue
            if modality_filter and modality != modality_filter:
                continue

            event = normalize_appointment(record)
            event.update(
                {
                    "profissionalNome": doctor.get("nome") or record.get("medicoNome"),
                    "profissionalEspecialidade": specialty,
                    "clinicaNome": (
                        clinic.get("nome")
                        or clinic.get("name")
                        or record.get("clinicaNome")
                    ),
                    "pacienteNome": (
                        patient.get("nome")
                        or record.get("pacienteNome")
                        if role in {"admin", "medico"}
                        else None
                    ),
                    "modalidade": record.get("modalidade") or "presencial",
                    "isDemo": is_demo,
                    "dataOrigin": record.get("dataOrigin") or "real",
                }
            )
            events.append(event)

        events.sort(
            key=lambda item: (
                str(item.get("data", "")),
                str(item.get("hora", "")),
                str(item.get("profissionalNome", "")),
            )
        )

        blocks = []
        for doctor in (
            [doctors_by_id[str(allowed_doctor_id)]]
            if role == "medico" and allowed_doctor_id is not None
            else (doctors_by_id.values() if role == "admin" else [])
        ):
            if not isinstance(doctor, dict):
                continue
            if is_admin(actor) and doctor_filter and str(
                as_id(doctor.get("id"))
            ) != str(as_id(doctor_filter)):
                continue
            agenda = doctor.get("agenda")
            entries = []
            if isinstance(agenda, dict):
                entries = agenda.get("bloqueios", [])
            elif isinstance(agenda, list):
                entries = [
                    block
                    for item in agenda
                    for block in (
                        item.get("bloqueios", [])
                        if isinstance(item, dict)
                        else []
                    )
                ]
            for block in entries:
                if not isinstance(block, dict):
                    continue
                block_date = str(block.get("data", "")).strip()
                if data_from and block_date and block_date < data_from:
                    continue
                if data_to and block_date and block_date > data_to:
                    continue
                blocks.append(
                    {
                        "id": block.get("id") or f"block-{doctor.get('id')}-{block_date}-{block.get('inicio')}-{block.get('fim')}",
                        "medicoId": doctor.get("id"),
                        "profissionalNome": doctor.get("nome"),
                        "data": block_date,
                        "inicio": block.get("inicio"),
                        "fim": block.get("fim"),
                        "motivo": block.get("motivo") or "Horário bloqueado",
                        "isBlock": True,
                        "isDemo": bool(
                            doctor.get("isDemo") is True
                            or str(doctor.get("dataOrigin", "")).casefold() == "demo"
                        ),
                    }
                )

        if role in {"paciente"}:
            blocks = []

        normalized_statuses = [
            str(item.get("status", "pendente_confirmacao")).casefold()
            for item in events
        ]
        summary = {
            "total": len(events),
            "pendentes": sum(
                status in {"pendente_confirmacao", "pendente", "agendado"}
                for status in normalized_statuses
            ),
            "confirmadas": sum(
                status in {"confirmado", "confirmada"}
                for status in normalized_statuses
            ),
            "canceladas": sum(
                status in {"cancelado", "cancelada"}
                for status in normalized_statuses
            ),
            "concluidas": sum(
                status in {"concluido", "concluida"}
                for status in normalized_statuses
            ),
            "demonstracao": sum(
                bool(item.get("isDemo")) for item in events
            ),
            "bloqueios": len(blocks),
        }
        return {
            "eventos": events,
            "bloqueios": blocks,
            "profissionais": (
                [
                    {
                        "id": item.get("id"),
                        "nome": item.get("nome"),
                        "especialidade": item.get("especialidade"),
                        "isDemo": item.get("isDemo") is True,
                    }
                    for item in doctors_by_id.values()
                    if role in {"admin"}
                    or str(as_id(item.get("id"))) == str(allowed_doctor_id)
                ]
                if role in {"admin", "medico"}
                else []
            ),
            "clinicas": (
                [
                    {
                        "id": item.get("id"),
                        "nome": item.get("nome") or item.get("name"),
                        "isDemo": item.get("isDemo") is True,
                    }
                    for item in clinics_by_id.values()
                ]
                if role == "admin"
                else []
            ),
            "resumo": summary,
            "periodo": {
                "dataInicial": data_from or None,
                "dataFinal": data_to or None,
            },
        }

    def save_block(self, payload, actor=None):
        if not isinstance(payload, dict):
            raise ServiceError("Os dados do bloqueio devem ser um objeto JSON", 400)
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        role = user_role(actor)
        if role not in {"medico", "admin"}:
            raise ServiceError("Somente médicos e administradores podem bloquear horários", 403)

        doctor_id = payload.get("medicoId", payload.get("doctorId"))
        if role == "medico":
            doctor = next(
                (
                    item
                    for item in self.repository.get_all("medicos")
                    if str(item.get("usuarioId", item.get("id")))
                    == str(actor.get("id"))
                ),
                None,
            )
            if doctor is None:
                raise ServiceError("Perfil profissional não encontrado", 404)
            doctor_id = doctor.get("id")
        if doctor_id is None:
            raise ServiceError("Profissional é obrigatório", 400)
        doctor = self._find_related("medicos", doctor_id)
        if doctor is None:
            raise ServiceError("Profissional não encontrado", 404)
        if role == "medico" and str(
            doctor.get("usuarioId", doctor.get("id"))
        ) != str(actor.get("id")):
            raise ServiceError("Acesso não autorizado", 403)

        block_date = str(payload.get("data", "")).strip()
        start = str(payload.get("inicio", "")).strip()
        end = str(payload.get("fim", "")).strip()
        self._validate_date_and_time(block_date, start)
        if not TIME_PATTERN.fullmatch(end):
            raise ServiceError("Horário final inválido; use HH:MM", 400)
        if end <= start:
            raise ServiceError("O horário final deve ser posterior ao horário inicial", 400)

        agenda = doctor.get("agenda")
        if not isinstance(agenda, dict):
            agenda = {}
        else:
            agenda = dict(agenda)
        existing_blocks = agenda.get("bloqueios")
        if not isinstance(existing_blocks, list):
            existing_blocks = []
        for existing_block in existing_blocks:
            if (
                isinstance(existing_block, dict)
                and str(existing_block.get("data", "")) == block_date
                and str(existing_block.get("inicio", "")) == start
                and str(existing_block.get("fim", "")) == end
            ):
                return {
                    "mensagem": "Este horário já estava bloqueado",
                    "bloqueio": existing_block,
                }

        requested_start = self._minute_of_day(start)
        requested_end = self._minute_of_day(end)
        for existing_block in existing_blocks:
            if not isinstance(existing_block, dict) or str(
                existing_block.get("data", "")
            ) != block_date:
                continue
            existing_start = existing_block.get("inicio")
            existing_end = existing_block.get("fim")
            if (
                not isinstance(existing_start, str)
                or not TIME_PATTERN.fullmatch(existing_start)
                or not isinstance(existing_end, str)
                or not TIME_PATTERN.fullmatch(existing_end)
                or (
                    self._minute_of_day(existing_start) < requested_end
                    and self._minute_of_day(existing_end) > requested_start
                )
            ):
                raise ServiceError(
                    "Este horário já está total ou parcialmente bloqueado", 409
                )
        numeric_ids = [
            item.get("id")
            for item in existing_blocks
            if isinstance(item, dict)
            and isinstance(item.get("id"), int)
            and not isinstance(item.get("id"), bool)
        ]
        block = {
            "id": max(numeric_ids, default=0) + 1,
            "data": block_date,
            "inicio": start,
            "fim": end,
            "motivo": str(payload.get("motivo", "Horário bloqueado")).strip()
            or "Horário bloqueado",
            "criadoPor": actor.get("id"),
            "criadoEm": datetime.now(timezone.utc).isoformat(),
        }
        agenda["bloqueios"] = [*existing_blocks, block]
        doctor["agenda"] = agenda
        self.repository.replace("medicos", doctor)

        notification_doctor_id = doctor.get("usuarioId") or doctor.get("id")
        if not is_admin(actor) or payload.get("notificar", True):
            numeric_notifications = [
                item.get("id")
                for item in self.repository.get_all("notificacoes")
                if isinstance(item.get("id"), int)
            ]
            self.repository.insert(
                "notificacoes",
                {
                    "id": max(numeric_notifications, default=0) + 1,
                    "usuarioId": notification_doctor_id,
                    "tipo": "bloqueio",
                    "titulo": "Horário bloqueado",
                    "mensagem": (
                        f"{doctor.get('nome')} teve o horário {start} às {end} "
                        f"bloqueado em {block_date}."
                    ),
                    "referenciaTipo": "agenda",
                    "referenciaId": doctor.get("id"),
                    "lida": False,
                    "lidaEm": None,
                    "criadoEm": datetime.now(timezone.utc).isoformat(),
                    "idempotenciaChave": (
                        f"agenda-block:{doctor.get('id')}:{block_date}:"
                        f"{start}:{end}"
                    ),
                },
            )
        return {
            "mensagem": "Horário bloqueado com sucesso",
            "bloqueio": block,
        }

    def list_appointments(self):
        return [
            normalize_appointment(item)
            for item in self.repository.get_all("agendamentos")
        ]

    def list_appointments_for(self, actor):
        records = self.repository.get_all("agendamentos")
        if not is_admin(actor):
            records = [
                record for record in records
                if self._owns_appointment(record, actor)
            ]
        return [normalize_appointment(item) for item in records]

    def save_appointment(
        self, payload, appointment_id=None, require_existing=False, actor=None
    ):
        if not isinstance(payload, dict):
            raise ServiceError("Os dados do agendamento devem ser um objeto JSON", 400)
        records = self.repository.get_all("agendamentos")
        appointment = dict(payload)
        aliases = {
            "pacienteId": "paciente_id",
            "medicoId": "medico_id",
            "pacienteNome": "paciente_nome",
            "medicoNome": "medico_nome",
            "medicoEspecialidade": "medico_especialidade",
            "clinicaId": "clinica_id",
        }
        for camel_key, snake_key in aliases.items():
            if camel_key in appointment and snake_key not in appointment:
                appointment[snake_key] = appointment[camel_key]
        if "triagemId" in appointment and "triagem_id" not in appointment:
            appointment["triagem_id"] = appointment["triagemId"]

        if appointment_id is None:
            appointment_id = appointment.get("id", appointment.get("agendamentoId"))
        existing = None
        if appointment_id is not None:
            existing = next(
                (item for item in records if str(item.get("id")) == str(appointment_id)),
                None,
            )
            if existing is None and require_existing:
                raise ServiceError("Agendamento não encontrado", 404)
            if existing is not None:
                self._authorize_appointment(existing, actor)
                appointment = {**existing, **appointment, "id": appointment_id}

        patient_id = as_id(
            appointment.get("pacienteId", appointment.get("paciente_id"))
        )
        doctor_id = as_id(appointment.get("medicoId", appointment.get("medico_id")))
        appointment_date = str(appointment.get("data", "")).strip()
        hour = str(appointment.get("hora", appointment.get("horario", ""))).strip()
        if (
            isinstance(patient_id, bool)
            or not isinstance(patient_id, (int, str))
            or isinstance(doctor_id, bool)
            or not isinstance(doctor_id, (int, str))
        ):
            raise ServiceError("Paciente e médico são obrigatórios", 400)
        if not str(patient_id).strip():
            raise ServiceError("Paciente inválido", 400)
        if not str(doctor_id).strip():
            raise ServiceError("Médico inválido", 400)
        self._validate_date_and_time(appointment_date, hour)

        patient = self._find_related("pacientes", patient_id)
        if patient is None:
            raise ServiceError("Paciente não encontrado", 404)
        doctor = self._find_related("medicos", doctor_id)
        if doctor is None:
            raise ServiceError("Médico não encontrado", 404)
        if (
            normalize_text(doctor.get("status")) != "ativo"
            or is_demo_professional(doctor)
            or not str(doctor.get("nome", "")).strip()
        ):
            raise ServiceError("Este profissional não está disponível para agendamento", 409)
        self._authorize_related(patient, doctor, actor)

        status = (
            appointment.get("status")
            or (
                "pendente_confirmacao"
                if existing is None
                else existing.get("status", "pendente_confirmacao")
            )
        )
        status = str(status).strip().casefold()
        if existing is None:
            status = "pendente_confirmacao"
        if existing is not None and actor is not None and not is_admin(actor):
            previous_status = str(
                existing.get("status", "pendente_confirmacao")
            ).strip().casefold()
            if status != previous_status:
                role = user_role(actor)
                if role == "paciente" and status not in {
                    "cancelado",
                    "cancelada",
                    "pendente_confirmacao",
                }:
                    raise ServiceError(
                        "Somente profissional ou administrador pode confirmar a consulta",
                        403,
                    )
                if role == "medico" and status not in {
                    "confirmado",
                    "confirmada",
                    "cancelado",
                    "cancelada",
                    "reagendado",
                    "reagendada",
                    "concluido",
                    "concluida",
                    "pendente_confirmacao",
                }:
                    raise ServiceError("Status de consulta inválido", 400)
        slot_is_active = normalize_text(status) not in INACTIVE_APPOINTMENT_STATUSES
        clinic_id = appointment.get("clinicaId", appointment.get("clinica_id"))
        triage_id = appointment.get("triagemId", appointment.get("triagem_id"))
        if triage_id == "":
            triage_id = None
        triage = None
        if triage_id is not None:
            triage = self.repository.get_by_id("triagens", triage_id)
            if triage is None:
                raise ServiceError("Pré-triagem não encontrada", 404)
            if triage.get("estado") != "pending_matchmaking":
                raise ServiceError(
                    "A pré-triagem não está pronta para vincular um agendamento",
                    409,
                )
            if as_id(triage.get("pacienteId")) != patient_id:
                raise ServiceError(
                    "A pré-triagem não pertence ao paciente informado", 400
                )
            if actor and not is_admin(actor) and (
                str(triage.get("usuarioId")) != str(actor.get("id"))
            ):
                raise ServiceError("Acesso não autorizado", 403)
            latest_search = (triage.get("matchmaking") or {}).get("ultimaBusca") or {}
            searched_doctors = {
                str(item) for item in latest_search.get("profissionaisIds", [])
            }
            if str(doctor_id) not in searched_doctors:
                raise ServiceError(
                    "Escolha um profissional retornado pela busca desta pré-triagem",
                    409,
                )

        request_key = appointment.get("clientRequestId") or appointment.get(
            "client_request_id"
        )
        if request_key is not None and existing is None:
            if not isinstance(request_key, str) or not request_key.strip() or len(request_key) > 120:
                raise ServiceError("Identificador da solicitação inválido", 400)
            request_key = request_key.strip()
            prior_request = self.repository.find_by_field(
                "agendamentos", "clientRequestId", request_key
            )
            if prior_request is not None:
                if (
                    str(prior_request.get("pacienteId", prior_request.get("paciente_id")))
                    != str(patient_id)
                    or str(prior_request.get("medicoId", prior_request.get("medico_id")))
                    != str(doctor_id)
                    or str(prior_request.get("data")) != appointment_date
                    or str(prior_request.get("hora", prior_request.get("horario"))) != hour
                ):
                    raise ServiceError(
                        "Esta solicitação já foi usada para outro agendamento", 409
                    )
                self._authorize_appointment(prior_request, actor)
                return normalize_appointment(prior_request), 200

        slot_context = self._slot_context(
            doctor,
            appointment_date,
            hour,
            clinic_id=clinic_id,
        )
        if slot_is_active and slot_context is None:
            registered_slot = self._slot_context(
                doctor,
                appointment_date,
                hour,
                clinic_id=clinic_id,
                include_unavailable=True,
            )
            if registered_slot is None:
                raise ServiceError(
                    "Não há agenda cadastrada confirmando esse horário para o profissional",
                    400,
                )
            raise ServiceError("Horário indisponível ou bloqueado", 409)
        if slot_is_active and not self.is_slot_available(
            doctor_id,
            appointment_date,
            hour,
            clinic_id=clinic_id,
            exclude_appointment_id=appointment_id,
        ):
            raise ServiceError("Horário indisponível para este médico", 409)

        actual_clinic_id = (
            slot_context.get("clinicaId") if slot_context else clinic_id
        )
        appointment.update(
            {
                "pacienteId": patient_id,
                "paciente_id": patient_id,
                "medicoId": doctor_id,
                "medico_id": doctor_id,
                "data": appointment_date,
                "hora": hour,
                "pacienteNome": appointment.get("pacienteNome") or patient.get("nome"),
                "pacienteTelefone": appointment.get("pacienteTelefone") or patient.get("telefone", ""),
                "medicoNome": doctor.get("nome"),
                "medicoEspecialidade": appointment.get("medicoEspecialidade")
                or doctor.get("especialidade"),
                "status": status,
                "slotAtivo": slot_is_active,
                "slotKey": f"{doctor_id}|{appointment_date}|{hour}" if slot_is_active else None,
                "slotLocks": self._slot_lock_keys(
                    doctor_id,
                    appointment_date,
                    hour,
                    slot_context["duracaoMinutos"] if slot_context else 0,
                ) if slot_is_active else [],
                "duracaoMinutos": (
                    slot_context["duracaoMinutos"] if slot_context else None
                ),
            }
        )
        if actual_clinic_id is not None:
            appointment["clinicaId"] = actual_clinic_id
            appointment["clinica_id"] = actual_clinic_id
        if request_key:
            appointment["clientRequestId"] = request_key
        if triage_id is not None:
            appointment["triagemId"] = triage_id
            appointment["triagem_id"] = triage_id

        if is_admin(actor) and existing is not None:
            self._record_admin_audit(
                actor,
                "atualizar_agendamento",
                existing,
                appointment,
            )

        if existing is None:
            numeric_ids = [
                item.get("id")
                for item in records
                if isinstance(item.get("id"), int)
                and not isinstance(item.get("id"), bool)
            ]
            appointment["id"] = max(numeric_ids, default=0) + 1
            try:
                self.repository.insert("agendamentos", appointment)
            except DuplicateKeyError as error:
                raise ServiceError(
                    "O horário acabou de ser reservado por outra pessoa. Escolha outro.",
                    409,
                ) from error
        else:
            self.repository.replace("agendamentos", appointment)

        normalized = normalize_appointment(appointment)
        self._emit_appointment_notifications(
            existing,
            appointment,
            patient,
            doctor,
            actual_clinic_id,
        )
        return normalized, 201 if existing is None else 200

    def _emit_appointment_notifications(
        self,
        previous,
        appointment,
        patient,
        doctor,
        clinic_id,
    ):
        if (
            appointment.get("isDemo") is True
            or str(appointment.get("dataOrigin", "")).casefold() == "demo"
            or patient.get("isDemo") is True
            or doctor.get("isDemo") is True
        ):
            return
        appointment_id = appointment.get("id")
        date = appointment.get("data")
        hour = appointment.get("hora", appointment.get("horario"))
        status = str(
            appointment.get("status", "pendente_confirmacao")
        ).strip().casefold()

        if previous is None:
            event = "solicitacao"
            patient_title = "Solicitação enviada"
            patient_message = (
                f"Sua solicitação de consulta foi enviada para "
                f"{doctor.get('nome')} em {date} às {hour}. "
                "Aguarde a confirmação da clínica ou do profissional."
            )
            professional_title = "Nova solicitação de consulta"
            professional_message = (
                f"{patient.get('nome')} solicitou consulta em {date} às {hour}. "
                "A solicitação aguarda confirmação."
            )
        else:
            previous_status = str(
                previous.get("status", "pendente_confirmacao")
            ).strip().casefold()
            previous_date = previous.get("data")
            previous_hour = previous.get("hora", previous.get("horario"))
            if status in {"cancelado", "cancelada"}:
                event = "cancelamento"
                patient_title = "Consulta cancelada"
                patient_message = (
                    f"A consulta com {doctor.get('nome')} em {date} às {hour} "
                    "foi cancelada."
                )
                professional_title = "Consulta cancelada"
                professional_message = (
                    f"A consulta de {patient.get('nome')} em {date} às {hour} "
                    "foi cancelada."
                )
            elif status in {"confirmado", "confirmada"}:
                event = "confirmacao"
                patient_title = "Consulta confirmada"
                patient_message = (
                    f"Sua consulta com {doctor.get('nome')} foi confirmada "
                    f"para {date} às {hour}."
                )
                professional_title = "Consulta confirmada"
                professional_message = (
                    f"A consulta de {patient.get('nome')} foi confirmada "
                    f"para {date} às {hour}."
                )
            elif status in {"reagendado", "reagendada"} or (
                previous_date != date or previous_hour != hour
            ):
                event = "reagendamento"
                patient_title = "Consulta reagendada"
                patient_message = (
                    f"Sua consulta com {doctor.get('nome')} foi reagendada "
                    f"para {date} às {hour}."
                )
                professional_title = "Consulta reagendada"
                professional_message = (
                    f"A consulta de {patient.get('nome')} foi reagendada "
                    f"para {date} às {hour}."
                )
            else:
                return

        recipients = []
        patient_recipient = patient.get("usuarioId") or patient.get("id")
        doctor_recipient = doctor.get("usuarioId") or doctor.get("id")
        if patient_recipient is not None:
            recipients.append(
                (patient_recipient, patient_title, patient_message)
            )
        if doctor_recipient is not None:
            recipients.append(
                (
                    doctor_recipient,
                    professional_title,
                    professional_message,
                )
            )
        if clinic_id is not None:
            clinic = self._find_related("clinicas", clinic_id)
            clinic_recipient = (
                clinic.get("usuarioId") or clinic.get("id")
                if clinic
                else None
            )
            if clinic_recipient is not None:
                recipients.append(
                    (
                        clinic_recipient,
                        professional_title,
                        professional_message,
                    )
                )

        for recipient_id, title, message in recipients:
            idempotency_key = (
                f"appointment:{appointment_id}:{event}:"
                f"{recipient_id}"
            )
            if any(
                item.get("idempotenciaChave") == idempotency_key
                for item in self.repository.get_all("notificacoes")
            ):
                continue
            numeric_ids = [
                item.get("id")
                for item in self.repository.get_all("notificacoes")
                if isinstance(item.get("id"), int)
                and not isinstance(item.get("id"), bool)
            ]
            self.repository.insert(
                "notificacoes",
                {
                    "id": max(numeric_ids, default=0) + 1,
                    "usuarioId": recipient_id,
                    "tipo": event,
                    "titulo": title,
                    "mensagem": message,
                    "referenciaTipo": "agendamento",
                    "referenciaId": appointment_id,
                    "lida": False,
                    "lidaEm": None,
                    "criadoEm": datetime.now(timezone.utc).isoformat(),
                    "idempotenciaChave": idempotency_key,
                },
            )

    def _record_admin_audit(self, actor, action, before, after):
        numeric_ids = [
            item.get("id")
            for item in self.repository.get_all("logs")
            if isinstance(item.get("id"), int)
        ]
        self.repository.insert(
            "logs",
            {
                "id": max(numeric_ids, default=0) + 1,
                "usuarioId": actor.get("id"),
                "usuarioNome": actor.get("nome"),
                "acao": action,
                "entidadeTipo": "agendamento",
                "entidadeId": after.get("id"),
                "antes": normalize_appointment(before),
                "depois": normalize_appointment(after),
                "criadoEm": datetime.now(timezone.utc).isoformat(),
                "isDemo": bool(
                    after.get("isDemo") is True
                    or before.get("isDemo") is True
                ),
            },
        )

    def create_legacy_appointment(self, payload, actor=None):
        appointment, _ = self.save_appointment(payload, actor=actor)
        return appointment

    def get_appointment(self, appointment_id, actor=None):
        appointment = next(
            (
                item for item in self.repository.get_all("agendamentos")
                if str(item.get("id")) == str(appointment_id)
            ),
            None,
        )
        if appointment is None:
            raise ServiceError("Agendamento não encontrado", 404)
        self._authorize_appointment(appointment, actor)
        return normalize_appointment(appointment)

    def delete_appointment(self, appointment_id, actor=None):
        appointment = next(
            (
                item for item in self.repository.get_all("agendamentos")
                if str(item.get("id")) == str(appointment_id)
            ),
            None,
        )
        if appointment is None:
            raise ServiceError("Agendamento não encontrado", 404)
        self._authorize_appointment(appointment, actor)
        if is_admin(actor):
            self._record_admin_audit(
                actor,
                "cancelar_agendamento",
                appointment,
                {
                    **appointment,
                    "status": "cancelado",
                    "slotAtivo": False,
                },
            )
        self.repository.delete("agendamentos", appointment.get("id"))
        return {
            "mensagem": "Agendamento excluído",
            "agendamento": normalize_appointment(appointment),
        }

    def is_slot_available(
        self,
        doctor_id,
        date,
        hour,
        clinic_id=None,
        exclude_appointment_id=None,
    ):
        if not date or not hour:
            return False
        doctor = self._find_related("medicos", doctor_id)
        if (
            doctor is None
            or normalize_text(doctor.get("status")) != "ativo"
            or is_demo_professional(doctor)
        ):
            return False
        slot = self._slot_context(doctor, date, hour, clinic_id=clinic_id)
        if slot is None:
            return False
        start = self._minute_of_day(hour)
        end = start + slot["duracaoMinutos"]
        for appointment in self.repository.get_all("agendamentos"):
            if str(appointment.get("id")) == str(exclude_appointment_id):
                continue
            if normalize_text(appointment.get("status")) in INACTIVE_APPOINTMENT_STATUSES:
                continue
            if (
                str(as_id(appointment.get("medicoId", appointment.get("medico_id"))))
                != str(as_id(doctor_id))
                or str(appointment.get("data", "")) != str(date)
            ):
                continue
            booked_hour = appointment.get("hora", appointment.get("horario"))
            if not isinstance(booked_hour, str) or not TIME_PATTERN.fullmatch(booked_hour):
                continue
            booked_start = self._minute_of_day(booked_hour)
            booked_duration = appointment.get("duracaoMinutos") or slot["duracaoMinutos"]
            try:
                booked_duration = int(booked_duration)
            except (TypeError, ValueError):
                booked_duration = slot["duracaoMinutos"]
            if booked_start < end and booked_start + booked_duration > start:
                return False
        return True

    def get_availability(self, doctor_id, date, hours=None, clinic_id=None):
        if not isinstance(date, str) or not date.strip():
            raise ServiceError("Informe uma data para consultar horários", 400)
        date = date.strip()
        parsed_date = self._parse_date(date)
        if parsed_date < calendar_date.today():
            raise ServiceError("A data não pode estar no passado", 400)
        if hours is not None and not isinstance(hours, list):
            raise ServiceError("A lista de horários é inválida", 400)
        requested = []
        for hour in hours or []:
            if not isinstance(hour, str) or not TIME_PATTERN.fullmatch(hour):
                raise ServiceError("Horário inválido; use HH:MM", 400)
            if hour not in requested:
                requested.append(hour)

        doctor = self._find_related("medicos", doctor_id)
        if doctor is None:
            raise ServiceError("Médico não encontrado", 404)
        if normalize_text(doctor.get("status")) != "ativo" or is_demo_professional(doctor):
            raise ServiceError("Este profissional não está disponível", 404)

        configured = self._schedule_entries(doctor)
        if not configured:
            requested = []
        slots = self._scheduled_slots(doctor, date, clinic_id=clinic_id)
        registered_slots = (
            self._scheduled_slots(
                doctor,
                date,
                clinic_id=clinic_id,
                include_unavailable=True,
            )
            if requested
            else []
        )
        if requested:
            by_hour = {}
            for slot in slots:
                by_hour.setdefault(slot["hora"], slot)
            registered_hours = {slot["hora"] for slot in registered_slots}
            if configured and any(hour not in registered_hours for hour in requested):
                raise ServiceError(
                    "O horário solicitado não consta na agenda cadastrada",
                    400,
                )
            response_slots = []
            for hour in requested:
                slot = by_hour.get(hour)
                response_slots.append(
                    {
                        "hora": hour,
                        "disponivel": bool(
                            slot
                            and self.is_slot_available(
                                doctor_id,
                                date,
                                hour,
                                clinic_id=(slot or {}).get("clinicaId", clinic_id),
                            )
                        ),
                        **({"clinicaId": slot["clinicaId"]} if slot and slot.get("clinicaId") is not None else {}),
                                **({"clinicaNome": slot["clinicaNome"]} if slot and slot.get("clinicaNome") else {}),
                    }
                )
        else:
            response_slots = [
                {
                    "hora": slot["hora"],
                    "clinicaId": slot.get("clinicaId"),
                    "clinicaNome": slot.get("clinicaNome"),
                    "duracaoMinutos": slot["duracaoMinutos"],
                    "disponivel": self.is_slot_available(
                        doctor_id,
                        date,
                        slot["hora"],
                        clinic_id=slot.get("clinicaId"),
                    ),
                }
                for slot in slots
            ]
        agenda_configurada = bool(configured)
        return {
            "medicoId": doctor_id,
            "data": date,
            "verificada": agenda_configurada,
            "estado": (
                "agenda_verificada"
                if agenda_configurada
                else "agenda_nao_cadastrada"
            ),
            "origem": "agenda_profissional",
            "horarios": response_slots,
        }

    def _scheduled_slots(
        self,
        doctor,
        date,
        clinic_id=None,
        include_unavailable=False,
    ):
        parsed_date = self._parse_date(date)
        result = []
        seen = set()
        weekday_number = str(parsed_date.isoweekday())
        weekday_name = (
            "segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"
        )[parsed_date.weekday()]
        for entry in self._schedule_entries(doctor):
            entry_clinic = entry.get("clinicaId")
            if clinic_id is not None and str(as_id(entry_clinic)) != str(as_id(clinic_id)):
                continue
            duration = entry.get("duracaoConsultaMinutos")
            try:
                duration = int(duration)
            except (TypeError, ValueError):
                continue
            if not 5 <= duration <= 240:
                continue
            windows_by_day = (
                entry.get("horariosSemana")
                or entry.get("horariosPorDia")
                or entry.get("diasSemana")
            )
            if not isinstance(windows_by_day, dict):
                continue
            windows = windows_by_day.get(weekday_number, windows_by_day.get(weekday_name, []))
            if not isinstance(windows, list):
                continue
            zone_name = entry.get("fusoHorario") or "America/Sao_Paulo"
            try:
                zone = ZoneInfo(zone_name)
            except (ZoneInfoNotFoundError, TypeError):
                continue
            now = datetime.now(zone)
            for window in windows:
                if not isinstance(window, dict):
                    continue
                start_text = window.get("inicio")
                end_text = window.get("fim")
                if (
                    not isinstance(start_text, str)
                    or not TIME_PATTERN.fullmatch(start_text)
                    or not isinstance(end_text, str)
                    or not TIME_PATTERN.fullmatch(end_text)
                ):
                    continue
                start = self._minute_of_day(start_text)
                end = self._minute_of_day(end_text)
                if end <= start:
                    continue
                current = start
                while current + duration <= end:
                    hour = f"{current // 60:02d}:{current % 60:02d}"
                    slot_start = datetime.combine(parsed_date, time(current // 60, current % 60), zone)
                    slot_end = slot_start + timedelta(minutes=duration)
                    is_future = parsed_date > now.date() or slot_start > now
                    is_blocked = self._is_blocked(
                        entry.get("bloqueios", []), date, current, current + duration
                    )
                    if include_unavailable or (is_future and not is_blocked):
                        marker = (hour, str(entry_clinic or ""))
                        if marker not in seen:
                            seen.add(marker)
                            result.append(
                                {
                                    "hora": hour,
                                    "clinicaId": entry_clinic,
                                    "clinicaNome": entry.get("_clinicaNome"),
                                    "duracaoMinutos": duration,
                                    "fim": slot_end.strftime("%H:%M"),
                                }
                            )
                    current += duration
        result.sort(
            key=lambda item: (
                item["hora"],
                str(item.get("clinicaId") or ""),
            )
        )
        conflicting = set()
        for index, current in enumerate(result):
            current_start = self._minute_of_day(current["hora"])
            current_end = current_start + current["duracaoMinutos"]
            for other_index in range(index + 1, len(result)):
                other = result[other_index]
                other_start = self._minute_of_day(other["hora"])
                other_end = other_start + other["duracaoMinutos"]
                if current_start < other_end and other_start < current_end:
                    conflicting.update((index, other_index))
        return [
            item for index, item in enumerate(result) if index not in conflicting
        ]

    def _schedule_entries(self, doctor):
        agenda = doctor.get("agenda")
        if isinstance(agenda, list):
            entries = agenda
            defaults = {}
        elif isinstance(agenda, dict):
            entries = agenda.get("porClinica", agenda.get("agendas"))
            defaults = {
                key: value
                for key, value in agenda.items()
                if key not in {"porClinica", "agendas"}
            }
            if not isinstance(entries, list):
                entries = [agenda]
        else:
            return []

        clinic_ids = doctor.get("clinicaIds") or doctor.get("clinicasIds") or []
        if not isinstance(clinic_ids, list):
            clinic_ids = [clinic_ids]
        if doctor.get("clinicaId") is not None:
            clinic_ids.append(doctor["clinicaId"])
        clinic_ids = list(dict.fromkeys(str(item) for item in clinic_ids if item is not None))
        doctor_clinic = doctor.get("clinicaId")
        if doctor_clinic is None and len(clinic_ids) == 1:
            doctor_clinic = clinic_ids[0]

        result = []
        for item in entries:
            if not isinstance(item, dict):
                continue
            entry = {**defaults, **item}
            if entry.get("porClinica") or entry.get("agendas"):
                continue
            entry_clinic = entry.get("clinicaId", doctor_clinic)
            if clinic_ids and entry_clinic is not None and str(entry_clinic) not in clinic_ids:
                continue
            if clinic_ids and len(clinic_ids) > 1 and entry_clinic is None:
                continue
            duration = entry.get("duracaoConsultaMinutos")
            schedule = (
                entry.get("horariosSemana")
                or entry.get("horariosPorDia")
                or entry.get("diasSemana")
            )
            if (
                isinstance(duration, bool)
                or not isinstance(duration, int)
                or not 5 <= duration <= 240
                or not isinstance(schedule, dict)
            ):
                continue
            has_valid_window = any(
                isinstance(window, dict)
                and isinstance(window.get("inicio"), str)
                and TIME_PATTERN.fullmatch(window["inicio"])
                and isinstance(window.get("fim"), str)
                and TIME_PATTERN.fullmatch(window["fim"])
                and window["fim"] > window["inicio"]
                for windows in schedule.values()
                if isinstance(windows, list)
                for window in windows
            )
            if not has_valid_window:
                continue
            if entry_clinic is not None:
                clinic = self._find_related("clinicas", entry_clinic)
                if clinic is None or normalize_text(clinic.get("status", "ativo")) != "ativo":
                    continue
                entry["_clinicaNome"] = clinic.get("nome") or clinic.get("name")
            else:
                entry["_clinicaNome"] = (
                    doctor.get("clinicaNome") or doctor.get("clinica")
                )
            result.append(entry)
        return result

    def _slot_context(
        self,
        doctor,
        date,
        hour,
        clinic_id=None,
        include_unavailable=False,
    ):
        if not isinstance(hour, str) or not TIME_PATTERN.fullmatch(hour):
            return None
        slot = next(
            (
                item for item in self._scheduled_slots(
                    doctor,
                    date,
                    clinic_id,
                    include_unavailable=include_unavailable,
                )
                if item["hora"] == hour
            ),
            None,
        )
        return slot

    @staticmethod
    def _is_blocked(blocks, date, start, end):
        if not isinstance(blocks, list):
            return False
        for block in blocks:
            if not isinstance(block, dict) or str(block.get("data", "")) != str(date):
                continue
            block_start = block.get("inicio")
            block_end = block.get("fim")
            if not block_start or not block_end:
                return True
            if (
                not isinstance(block_start, str)
                or not TIME_PATTERN.fullmatch(block_start)
                or not isinstance(block_end, str)
                or not TIME_PATTERN.fullmatch(block_end)
            ):
                return True
            block_start_minute = AppointmentService._minute_of_day(block_start)
            block_end_minute = AppointmentService._minute_of_day(block_end)
            if block_start_minute < end and block_end_minute > start:
                return True
        return False

    @staticmethod
    def _minute_of_day(value):
        hour, minute = map(int, value.split(":"))
        return hour * 60 + minute

    @classmethod
    def _slot_lock_keys(cls, doctor_id, date, hour, duration):
        start = cls._minute_of_day(hour)
        return [
            f"{doctor_id}|{date}|{minute}"
            for minute in range(start, start + duration)
        ]

    @staticmethod
    def _parse_date(date):
        try:
            return datetime.strptime(date, "%Y-%m-%d").date()
        except (TypeError, ValueError) as error:
            raise ServiceError("Data inválida; use YYYY-MM-DD", 400) from error

    def _validate_date_and_time(self, date, hour):
        parsed_date = self._parse_date(date)
        if parsed_date < calendar_date.today():
            raise ServiceError("A data do agendamento não pode estar no passado", 400)
        if not isinstance(hour, str) or not TIME_PATTERN.fullmatch(hour):
            raise ServiceError("Horário inválido; use HH:MM", 400)

    def _authorize_appointment(self, appointment, actor):
        if actor is None or is_admin(actor):
            return
        if not self._owns_appointment(appointment, actor):
            raise ServiceError("Acesso não autorizado", 403)

    def _authorize_related(self, patient, doctor, actor):
        if actor is None or is_admin(actor):
            return
        role = user_role(actor)
        if role == "paciente" and self._owns_profile(patient, actor):
            return
        if role == "medico" and self._owns_profile(doctor, actor):
            return
        raise ServiceError("Acesso não autorizado", 403)

    def _owns_appointment(self, appointment, actor):
        patient_id = appointment.get("pacienteId", appointment.get("paciente_id"))
        doctor_id = appointment.get("medicoId", appointment.get("medico_id"))
        patient = self._find_related("pacientes", patient_id)
        doctor = self._find_related("medicos", doctor_id)
        return bool(
            patient and self._owns_profile(patient, actor)
            or doctor and self._owns_profile(doctor, actor)
        )

    def _find_related(self, collection, record_id):
        if record_id is None:
            return None
        return next(
            (
                item for item in self.repository.get_all(collection)
                if str(as_id(item.get("id"))) == str(as_id(record_id))
            ),
            None,
        )

    @staticmethod
    def _owns_profile(profile, actor):
        return owns_profile(profile, actor)
