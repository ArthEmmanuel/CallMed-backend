import re
from datetime import date as calendar_date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pymongo.errors import DuplicateKeyError

from repositories.data_repository import DataRepository
from services.authorization import is_admin, user_role
from services.errors import ServiceError
from services.helpers import (
    as_id,
    is_demo_professional,
    is_explicitly_demo,
    is_hidden_professional,
    normalize_appointment,
    normalize_text,
    owns_profile,
)
from services.modality import (
    PRESENCIAL,
    ONLINE,
    MODALIDADES,
    DEFAULT_MODALIDADE,
    doctor_modalities as _doctor_modalities,
    doctor_offers as _doctor_offers,
    normalize_modality as _normalize_modality,
)


TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
INACTIVE_APPOINTMENT_STATUSES = {
    "cancelado",
    "cancelada",
    "cancelled",
    "recusado",
    "recusada",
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
        viewer_profile = None
        if role == "medico":
            doctor = next(
                (
                    item
                    for item in self.repository.get_all("medicos")
                    if owns_profile(item, actor)
                ),
                None,
            )
            if doctor is None:
                raise ServiceError("Perfil profissional não encontrado", 404)
            viewer_profile = doctor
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
                    if owns_profile(item, actor)
                ),
                None,
            )
            if patient is None:
                raise ServiceError("Perfil de paciente não encontrado", 404)
            viewer_profile = patient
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
        modality_filter = _normalize_modality(filters.get("modalidade")) or ""
        patient_search = normalize_text(
            filters.get("busca") or filters.get("paciente") or ""
        )
        include_demo = str(filters.get("incluirDemonstracao", "false")).lower() in {
            "true",
            "1",
            "yes",
        }
        # Contas explicitamente demonstrativas enxergam os próprios registros
        # fictícios na agenda; cada evento continua marcado como DEMO na UI.
        # Isso evita o dashboard contar consultas que a agenda esconde.
        if role in {"paciente", "medico"} and (
            is_explicitly_demo(actor) or is_explicitly_demo(viewer_profile)
        ):
            include_demo = True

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
        triages_by_id = (
            {
                str(item.get("id")): item
                for item in self.repository.get_all("triagens")
                if item.get("id") is not None
            }
            if role in {"admin", "medico"}
            else {}
        )

        events = []
        for record in records:
            # ``dataOrigin`` é apenas metadado de origem. Registros fictícios
            # operacionais devem aparecer normalmente; somente ``isDemo``
            # sinaliza conteúdo que deve ficar oculto das rotinas reais.
            is_demo = record.get("isDemo") is True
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
            patient_name = patient.get("nome") or record.get("pacienteNome")
            if (
                patient_search
                and role in {"admin", "medico"}
                and patient_search not in normalize_text(patient_name)
            ):
                continue
            clinic_id = as_id(record.get("clinicaId", record.get("clinica_id")))
            clinic = clinics_by_id.get(str(clinic_id), {})
            specialty = (
                record.get("medicoEspecialidade")
                or doctor.get("especialidade")
                or ""
            )
            modality = _normalize_modality(record.get("modalidade")) or DEFAULT_MODALIDADE
            if specialty_filter and normalize_text(specialty) != normalize_text(specialty_filter):
                continue
            if modality_filter and modality != modality_filter:
                continue

            event = normalize_appointment(record)
            triage_summary = None
            triage_ref = record.get("triagemId", record.get("triagem_id"))
            if role in {"admin", "medico"} and triage_ref is not None:
                triage_doc = triages_by_id.get(str(triage_ref))
                if triage_doc and isinstance(triage_doc.get("dados"), dict):
                    triage_data = triage_doc["dados"]
                    triage_summary = {
                        key: value
                        for key, value in {
                            "queixaPrincipal": triage_data.get("queixa_principal"),
                            "duracao": triage_data.get("duracao"),
                            "localizacao": triage_data.get("localizacao"),
                        }.items()
                        if value
                    } or None

            event.update(
                {
                    "profissionalNome": doctor.get("nome") or record.get("medicoNome"),
                    "profissionalEspecialidade": specialty,
                    "clinicaNome": (
                        clinic.get("nome")
                        or clinic.get("name")
                        or record.get("clinicaNome")
                    ),
                    "clinicaEndereco": (
                        clinic.get("endereco")
                        or clinic.get("localizacao")
                        or clinic.get("cidade")
                    ),
                    "pacienteNome": (
                        patient_name
                        if role in {"admin", "medico"}
                        else None
                    ),
                    "modalidade": _normalize_modality(record.get("modalidade")) or DEFAULT_MODALIDADE,
                    "duracaoMinutos": record.get("duracaoMinutos") or 30,
                    "resumoTriagem": triage_summary,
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
                        "clinicaId": block.get("clinicaId"),
                        "categoria": block.get("categoria") or "indisponibilidade_temporaria",
                        "data": block_date,
                        "inicio": block.get("inicio"),
                        "fim": block.get("fim"),
                        "motivo": block.get("motivo") or "Horário bloqueado",
                        "isBlock": True,
                        "isDemo": bool(doctor.get("isDemo") is True),
                    }
                )

        if role in {"paciente"}:
            blocks = []

        available_by_day = {}
        if role == "medico" and allowed_doctor_id is not None and data_from and data_to:
            doctor_obj = doctors_by_id.get(str(allowed_doctor_id))
            if doctor_obj:
                try:
                    start_dt = self._parse_date(data_from)
                    end_dt = self._parse_date(data_to)
                    if 0 <= (end_dt - start_dt).days <= 45:
                        today_dt = calendar_date.today()
                        cursor = max(start_dt, today_dt)
                        while cursor <= end_dt:
                            day_iso = cursor.isoformat()
                            day_slots = self._scheduled_slots(
                                doctor_obj, day_iso, clinic_id=clinic_filter
                            )
                            available_by_day[day_iso] = [
                                {
                                    "hora": slot["hora"],
                                    "fim": slot.get("fim"),
                                    "clinicaId": slot.get("clinicaId"),
                                    "clinicaNome": slot.get("clinicaNome"),
                                    "duracaoMinutos": slot.get("duracaoMinutos"),
                                    "disponivel": self.is_slot_available(
                                        allowed_doctor_id,
                                        day_iso,
                                        slot["hora"],
                                        clinic_id=slot.get("clinicaId"),
                                    ),
                                }
                                for slot in day_slots
                            ]
                            cursor += timedelta(days=1)
                except ServiceError:
                    available_by_day = {}

        doctor_clinics = []
        if role == "medico" and allowed_doctor_id is not None:
            doctor_obj = doctors_by_id.get(str(allowed_doctor_id), {})
            linked_ids = set()
            for field in ("clinicaId", "clinicaIds", "clinicasIds"):
                val = doctor_obj.get(field)
                if isinstance(val, list):
                    linked_ids.update(str(as_id(x)) for x in val if x is not None)
                elif val is not None:
                    linked_ids.add(str(as_id(val)))
            for ev in events:
                if ev.get("clinicaId") is not None:
                    linked_ids.add(str(as_id(ev["clinicaId"])))
            doctor_clinics = [
                {
                    "id": item.get("id"),
                    "nome": item.get("nome") or item.get("name"),
                    "isDemo": item.get("isDemo") is True,
                }
                for item in clinics_by_id.values()
                if str(as_id(item.get("id"))) in linked_ids
            ]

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
            "reagendadas": sum(
                status in {"reagendado", "reagendada"}
                for status in normalized_statuses
            ),
            "canceladas": sum(
                status in {"cancelado", "cancelada"}
                for status in normalized_statuses
            ),
            "recusadas": sum(
                status in {"recusado", "recusada"}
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
            "horariosLivres": sum(
                1
                for slots in available_by_day.values()
                for slot in slots
                if slot.get("disponivel")
            ),
        }
        return {
            "eventos": events,
            "bloqueios": blocks,
            "horariosDisponiveis": available_by_day,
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
                else doctor_clinics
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
                    if owns_profile(item, actor)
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
        if role == "medico" and not owns_profile(doctor, actor):
            raise ServiceError("Acesso não autorizado", 403)

        block_date = str(payload.get("data", "")).strip()
        end_date_raw = str(payload.get("dataFim", "")).strip() or block_date
        start = str(payload.get("inicio", "")).strip()
        end = str(payload.get("fim", "")).strip()
        self._validate_date_and_time(block_date, start)
        parsed_start_date = self._parse_date(block_date)
        parsed_end_date = self._parse_date(end_date_raw)
        if parsed_end_date < parsed_start_date:
            raise ServiceError("A data final deve ser igual ou posterior à data inicial", 400)
        if (parsed_end_date - parsed_start_date).days > 60:
            raise ServiceError("O bloqueio pode cobrir no máximo 60 dias por vez", 400)
        if not TIME_PATTERN.fullmatch(end):
            raise ServiceError("Horário final inválido; use HH:MM", 400)
        if end <= start:
            raise ServiceError("O horário final deve ser posterior ao horário inicial", 400)

        category = str(payload.get("categoria") or "").strip().casefold()
        allowed_categories = {
            "intervalo",
            "almoco",
            "compromisso",
            "reuniao",
            "ausencia",
            "ferias",
            "indisponibilidade_temporaria",
        }
        if category and category not in allowed_categories:
            raise ServiceError("Categoria de bloqueio inválida", 400)
        if not category:
            category = "indisponibilidade_temporaria"
        reason_default = {
            "intervalo": "Intervalo",
            "almoco": "Almoço",
            "compromisso": "Compromisso",
            "reuniao": "Reunião",
            "ausencia": "Ausência",
            "ferias": "Férias",
            "indisponibilidade_temporaria": "Indisponibilidade temporária",
        }[category]
        reason = str(payload.get("motivo") or "").strip() or reason_default
        confirm_conflict = bool(payload.get("confirmarConflito", False))
        block_clinic_id = payload.get("clinicaId")

        dates_to_block = []
        cursor = parsed_start_date
        while cursor <= parsed_end_date:
            dates_to_block.append(cursor.isoformat())
            cursor += timedelta(days=1)

        agenda = doctor.get("agenda")
        if not isinstance(agenda, dict):
            agenda = {}
        else:
            agenda = dict(agenda)
        existing_blocks = agenda.get("bloqueios")
        if not isinstance(existing_blocks, list):
            existing_blocks = []

        if len(dates_to_block) == 1:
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
        for day_iso in dates_to_block:
            for existing_block in existing_blocks:
                if not isinstance(existing_block, dict) or str(
                    existing_block.get("data", "")
                ) != day_iso:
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
                        f"Este horário já está total ou parcialmente bloqueado em {day_iso}",
                        409,
                    )

        if not confirm_conflict:
            doctor_id_str = str(as_id(doctor.get("id")))
            for appt in self.repository.get_all("agendamentos"):
                if str(as_id(appt.get("medicoId", appt.get("medico_id")))) != doctor_id_str:
                    continue
                if appt.get("isDemo") is True:
                    continue
                if normalize_text(appt.get("status")) in INACTIVE_APPOINTMENT_STATUSES:
                    continue
                appt_date = str(appt.get("data", ""))[:10]
                if appt_date not in dates_to_block:
                    continue
                appt_hour = str(appt.get("hora", appt.get("horario", "")))
                if not TIME_PATTERN.fullmatch(appt_hour):
                    continue
                appt_start = self._minute_of_day(appt_hour)
                appt_duration = appt.get("duracaoMinutos") or 30
                try:
                    appt_duration = int(appt_duration)
                except (TypeError, ValueError):
                    appt_duration = 30
                if appt_start < requested_end and appt_start + appt_duration > requested_start:
                    raise ServiceError(
                        f"Há uma consulta ativa em {appt_date} às {appt_hour} neste período. "
                        "Confirme o bloqueio mesmo assim ou resolva o atendimento antes.",
                        409,
                    )

        all_blocks = list(existing_blocks)
        if isinstance(doctor.get("agenda"), dict):
            for entry_key in ("porClinica", "agendas"):
                entries = doctor["agenda"].get(entry_key)
                if isinstance(entries, list):
                    all_blocks.extend(
                        block
                        for entry in entries
                        if isinstance(entry, dict)
                        for block in entry.get("bloqueios", [])
                        if isinstance(block, dict)
                    )
        elif isinstance(doctor.get("agenda"), list):
            all_blocks.extend(
                block
                for entry in doctor["agenda"]
                if isinstance(entry, dict)
                for block in entry.get("bloqueios", [])
                if isinstance(block, dict)
            )
        numeric_ids = [
            item.get("id")
            for item in all_blocks
            if isinstance(item, dict)
            and isinstance(item.get("id"), int)
            and not isinstance(item.get("id"), bool)
        ]
        next_block_id = max(numeric_ids, default=0) + 1
        created_blocks = []
        now_iso = datetime.now(timezone.utc).isoformat()
        for day_iso in dates_to_block:
            block = {
                "id": next_block_id,
                "data": day_iso,
                "inicio": start,
                "fim": end,
                "categoria": category,
                "motivo": reason,
                **({"clinicaId": block_clinic_id} if block_clinic_id not in (None, "") else {}),
                "criadoPor": actor.get("id"),
                "criadoEm": now_iso,
            }
            next_block_id += 1
            created_blocks.append(block)
        agenda["bloqueios"] = [*existing_blocks, *created_blocks]
        doctor["agenda"] = agenda
        self.repository.replace("medicos", doctor)

        notification_doctor_id = doctor.get("usuarioId") or doctor.get("id")
        if not is_admin(actor) or payload.get("notificar", True):
            for block in created_blocks:
                idem_key = (
                    f"agenda-block:{doctor.get('id')}:{block['data']}:"
                    f"{start}:{end}"
                )
                if any(
                    item.get("idempotenciaChave") == idem_key
                    for item in self.repository.get_all("notificacoes")
                ):
                    continue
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
                        "categoria": "agenda",
                        "titulo": "Horário bloqueado",
                        "mensagem": (
                            f"{doctor.get('nome')} teve o horário {start} às {end} "
                            f"bloqueado em {block['data']} ({reason})."
                        ),
                        "referenciaTipo": "agenda",
                        "referenciaId": doctor.get("id"),
                        "lida": False,
                        "lidaEm": None,
                        "criadoEm": now_iso,
                        "idempotenciaChave": idem_key,
                    },
                )
        return {
            "mensagem": (
                "Horário bloqueado com sucesso"
                if len(created_blocks) == 1
                else f"{len(created_blocks)} dias bloqueados com sucesso"
            ),
            "bloqueio": created_blocks[0],
            "bloqueios": created_blocks,
        }

    def delete_block(self, block_id, actor=None):
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        if user_role(actor) != "medico":
            raise ServiceError("Somente o profissional pode remover seus bloqueios", 403)
        doctor = next(
            (
                item for item in self.repository.get_all("medicos")
                if owns_profile(item, actor)
            ),
            None,
        )
        if doctor is None:
            raise ServiceError("Perfil profissional não encontrado", 404)
        agenda = doctor.get("agenda")
        if not isinstance(agenda, (dict, list)):
            raise ServiceError("Bloqueio não encontrado", 404)
        matches = []

        def remove_from_blocks(owner):
            blocks = owner.get("bloqueios")
            if not isinstance(blocks, list):
                return
            kept = []
            for block in blocks:
                if isinstance(block, dict) and str(block.get("id")) == str(block_id):
                    matches.append(block)
                else:
                    kept.append(block)
            owner["bloqueios"] = kept

        if isinstance(agenda, dict):
            remove_from_blocks(agenda)
            for key in ("porClinica", "agendas"):
                entries = agenda.get(key)
                if isinstance(entries, list):
                    for entry in entries:
                        if isinstance(entry, dict):
                            remove_from_blocks(entry)
        else:
            for entry in agenda:
                if isinstance(entry, dict):
                    remove_from_blocks(entry)

        if len(matches) > 1:
            raise ServiceError("O identificador do bloqueio está duplicado; nenhum registro foi alterado", 409)
        if not matches:
            raise ServiceError("Bloqueio não encontrado", 404)
        doctor["agenda"] = agenda
        self.repository.replace("medicos", doctor)
        return {"mensagem": "Bloqueio removido", "bloqueio": matches[0]}

    def list_linked_patients(
        self,
        actor,
        page=1,
        page_size=20,
        search="",
        filtro="todos",
        data_from="",
        data_to="",
    ):
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        if user_role(actor) != "medico":
            raise ServiceError("Esta lista está disponível somente para o profissional", 403)
        doctor = next(
            (
                item for item in self.repository.get_all("medicos")
                if owns_profile(item, actor)
            ),
            None,
        )
        if doctor is None:
            raise ServiceError("Perfil profissional não encontrado", 404)
        try:
            page = int(page)
            page_size = int(page_size)
        except (TypeError, ValueError) as error:
            raise ServiceError("Paginação inválida", 400) from error
        if page < 1 or page_size < 1 or page_size > 50:
            raise ServiceError("A página deve ser positiva e o limite deve estar entre 1 e 50", 400)

        filter_mode = str(filtro or "todos").strip().casefold()
        if filter_mode not in {"todos", "proximas", "historico"}:
            raise ServiceError("Filtro de pacientes inválido", 400)
        date_start = str(data_from or "").strip()
        date_end = str(data_to or "").strip()
        if date_start:
            self._parse_date(date_start)
        if date_end:
            self._parse_date(date_end)

        doctor_id = str(as_id(doctor.get("id")))
        today = calendar_date.today().isoformat()
        appointments = [
            record
            for record in self.repository.get_all("agendamentos")
            if str(as_id(record.get("medicoId", record.get("medico_id")))) == doctor_id
            and record.get("isDemo") is not True
        ]
        patients_by_id = {
            str(as_id(item.get("id"))): item
            for item in self.repository.get_all("pacientes")
        }
        grouped = {}
        for appointment in appointments:
            appointment_date = str(appointment.get("data", ""))[:10]
            if date_start and appointment_date < date_start:
                continue
            if date_end and appointment_date > date_end:
                continue
            patient_id = as_id(appointment.get("pacienteId", appointment.get("paciente_id")))
            patient_key = str(patient_id)
            patient = patients_by_id.get(patient_key)
            if patient is None:
                continue
            item = grouped.setdefault(
                patient_key,
                {
                    "id": patient.get("id"),
                    "nome": patient.get("nome") or appointment.get("pacienteNome") or "Paciente",
                    "proximaConsulta": None,
                    "ultimoAtendimento": None,
                    "consultasTotal": 0,
                    "consultasConcluidas": 0,
                },
            )
            item["consultasTotal"] += 1
            status = normalize_text(appointment.get("status", "pendente_confirmacao"))
            if status in {"concluido", "concluida", "completed"}:
                item["consultasConcluidas"] += 1
            if status not in INACTIVE_APPOINTMENT_STATUSES and appointment_date >= today:
                if (
                    item["proximaConsulta"] is None
                    or (appointment_date, str(appointment.get("hora", "")))
                    < (item["proximaConsulta"]["data"], item["proximaConsulta"]["hora"])
                ):
                    item["proximaConsulta"] = {
                        "id": appointment.get("id"),
                        "data": appointment_date,
                        "hora": str(appointment.get("hora", "")),
                        "status": appointment.get("status", "pendente_confirmacao"),
                        "modalidade": _normalize_modality(appointment.get("modalidade")) or DEFAULT_MODALIDADE,
                    }
            if status not in {"cancelado", "cancelada", "cancelled", "recusado", "recusada", "excluido", "excluida"}:
                if appointment_date < today or status in {"concluido", "concluida", "completed"}:
                    if (
                        item["ultimoAtendimento"] is None
                        or (appointment_date, str(appointment.get("hora", "")))
                        > (item["ultimoAtendimento"]["data"], item["ultimoAtendimento"]["hora"])
                    ):
                        item["ultimoAtendimento"] = {
                            "id": appointment.get("id"),
                            "data": appointment_date,
                            "hora": str(appointment.get("hora", "")),
                            "status": appointment.get("status"),
                        }

        normalized_search = normalize_text(search)
        patients = []
        for item in grouped.values():
            if normalized_search and normalized_search not in normalize_text(item["nome"]):
                continue
            if filter_mode == "proximas" and item["proximaConsulta"] is None:
                continue
            if filter_mode == "historico" and item["ultimoAtendimento"] is None:
                continue
            relationship_status = (
                "em_acompanhamento"
                if item["proximaConsulta"] is not None
                else ("atendimento_concluido" if item["consultasConcluidas"] > 0 else "vinculo_historico")
            )
            patients.append(
                {
                    **item,
                    "vinculo": "atendimento",
                    "estadoVinculo": relationship_status,
                }
            )
        patients.sort(
            key=lambda item: (
                item["proximaConsulta"] is None,
                item["proximaConsulta"]["data"] if item["proximaConsulta"] else "",
                item["proximaConsulta"]["hora"] if item["proximaConsulta"] else "",
                normalize_text(item["nome"]),
            )
        )
        total = len(patients)
        start = (page - 1) * page_size
        return {
            "pacientes": patients[start:start + page_size],
            "paginacao": {
                "pagina": page,
                "porPagina": page_size,
                "total": total,
                "totalPaginas": (total + page_size - 1) // page_size,
            },
        }

    def get_linked_patient_detail(self, patient_id, actor):
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        if user_role(actor) != "medico":
            raise ServiceError("Esta consulta está disponível somente para o profissional", 403)
        doctor = next(
            (
                item for item in self.repository.get_all("medicos")
                if owns_profile(item, actor)
            ),
            None,
        )
        if doctor is None:
            raise ServiceError("Perfil profissional não encontrado", 404)
        patient = self._find_related("pacientes", patient_id)
        if patient is None:
            raise ServiceError("Paciente não encontrado", 404)

        doctor_id_str = str(as_id(doctor.get("id")))
        patient_id_str = str(as_id(patient.get("id")))
        appointments = [
            record
            for record in self.repository.get_all("agendamentos")
            if str(as_id(record.get("medicoId", record.get("medico_id")))) == doctor_id_str
            and str(as_id(record.get("pacienteId", record.get("paciente_id")))) == patient_id_str
            and record.get("isDemo") is not True
        ]
        if not appointments:
            raise ServiceError(
                "Acesso negado: paciente não possui vínculo de atendimento com seu perfil",
                403,
            )

        clinics_by_id = {
            str(as_id(item.get("id"))): item
            for item in self.repository.get_all("clinicas")
        }
        triages_by_id = {
            str(item.get("id")): item
            for item in self.repository.get_all("triagens")
            if item.get("id") is not None
        }
        today = calendar_date.today().isoformat()
        next_appt = None
        last_appt = None
        history = []
        for appt in sorted(
            appointments,
            key=lambda item: (str(item.get("data", "")), str(item.get("hora", ""))),
            reverse=True,
        ):
            appt_date = str(appt.get("data", ""))[:10]
            appt_hour = str(appt.get("hora", appt.get("horario", "")))
            status = normalize_text(appt.get("status", "pendente_confirmacao"))
            clinic = clinics_by_id.get(
                str(as_id(appt.get("clinicaId", appt.get("clinica_id")))), {}
            )
            triage_ref = appt.get("triagemId", appt.get("triagem_id"))
            triage_doc = triages_by_id.get(str(triage_ref)) if triage_ref is not None else None
            triage_summary = None
            if triage_doc and isinstance(triage_doc.get("dados"), dict):
                triage_summary = {
                    key: value
                    for key, value in {
                        "queixaPrincipal": triage_doc["dados"].get("queixa_principal"),
                        "duracao": triage_doc["dados"].get("duracao"),
                        "localizacao": triage_doc["dados"].get("localizacao"),
                    }.items()
                    if value
                } or None
            if status not in INACTIVE_APPOINTMENT_STATUSES and appt_date >= today:
                if next_appt is None or (appt_date, appt_hour) < (next_appt["data"], next_appt["hora"]):
                    next_appt = {
                        "id": appt.get("id"),
                        "data": appt_date,
                        "hora": appt_hour,
                        "status": appt.get("status", "pendente_confirmacao"),
                        "modalidade": _normalize_modality(appt.get("modalidade")) or DEFAULT_MODALIDADE,
                    }
            if status not in {"cancelado", "cancelada", "cancelled", "recusado", "recusada", "excluido", "excluida"}:
                if appt_date < today or status in {"concluido", "concluida", "completed"}:
                    if last_appt is None or (appt_date, appt_hour) > (last_appt["data"], last_appt["hora"]):
                        last_appt = {
                            "id": appt.get("id"),
                            "data": appt_date,
                            "hora": appt_hour,
                            "status": appt.get("status"),
                        }
            history.append(
                {
                    "id": appt.get("id"),
                    "data": appt_date,
                    "hora": appt_hour,
                    "status": appt.get("status", "pendente_confirmacao"),
                    "modalidade": _normalize_modality(appt.get("modalidade")) or DEFAULT_MODALIDADE,
                    "clinicaNome": clinic.get("nome") or clinic.get("name") or appt.get("clinicaNome"),
                    "duracaoMinutos": appt.get("duracaoMinutos") or 30,
                    "observacoes": appt.get("observacoes"),
                    "resumoTriagem": triage_summary,
                }
            )
        return {
            "paciente": {
                "id": patient.get("id"),
                "nome": patient.get("nome") or "Paciente",
                "vinculo": "atendimento",
                "estadoVinculo": "em_acompanhamento" if next_appt else "vinculo_historico",
                "consultasTotal": len(appointments),
                "proximaConsulta": next_appt,
                "ultimoAtendimento": last_appt,
            },
            "consultas": history,
        }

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
                appointment = {**existing, **appointment, "id": existing.get("id")}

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
        candidate_status = str(
            appointment.get("status")
            or (
                "pendente_confirmacao"
                if existing is None
                else existing.get("status", "pendente_confirmacao")
            )
        ).strip().casefold()
        allow_existing_past_date = bool(
            existing is not None
            and str(existing.get("data", "")).strip() == appointment_date
            and str(existing.get("hora", existing.get("horario", ""))).strip() == hour
            and normalize_text(candidate_status) in INACTIVE_APPOINTMENT_STATUSES
        )
        self._validate_date_and_time(
            appointment_date,
            hour,
            allow_past=allow_existing_past_date,
        )

        patient = self._find_related("pacientes", patient_id)
        if patient is None:
            raise ServiceError("Paciente não encontrado", 404)
        doctor = self._find_related("medicos", doctor_id)
        if doctor is None:
            raise ServiceError("Médico não encontrado", 404)
        if (
            normalize_text(doctor.get("status")) != "ativo"
            or is_hidden_professional(doctor)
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
                    "recusado",
                    "recusada",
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

        # --- Modalidade de atendimento (fonte única: services.modality) ---
        raw_modality = appointment.get("modalidade")
        if (
            raw_modality is not None
            and str(raw_modality).strip()
            and _normalize_modality(raw_modality) is None
        ):
            raise ServiceError("Modalidade inválida. Use PRESENCIAL ou ONLINE.", 400)
        modality = _normalize_modality(raw_modality) or DEFAULT_MODALIDADE
        if not _doctor_offers(doctor, modality):
            raise ServiceError(
                "Este profissional não oferece a modalidade selecionada.", 409
            )
        appointment["modalidade"] = modality
        # Clínica: presencial exige clínica vinculada; online não exige unidade física.
        linked_clinic_ids = self._linked_clinic_ids(doctor)
        if modality == ONLINE:
            clinic_id = None
            appointment.pop("clinicaId", None)
            appointment.pop("clinica_id", None)
        else:
            # PRESENCIAL
            if clinic_id not in (None, "", 0):
                if linked_clinic_ids and str(as_id(clinic_id)) not in linked_clinic_ids:
                    raise ServiceError(
                        "A clínica selecionada não está vinculada ao profissional.", 400
                    )
                if self._find_related("clinicas", clinic_id) is None:
                    raise ServiceError("Clínica não encontrada.", 404)
            # profissional independente sem clínica cadastrada pode atender sem unidade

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
            modality=modality,
        )
        if slot_is_active and slot_context is None:
            registered_slot = self._slot_context(
                doctor,
                appointment_date,
                hour,
                clinic_id=clinic_id,
                include_unavailable=True,
                modality=modality,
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
            modality=modality,
        ):
            raise ServiceError("Horário indisponível para este médico", 409)

        actual_clinic_id = (
            slot_context.get("clinicaId") if slot_context else clinic_id
        )
        if modality == ONLINE:
            actual_clinic_id = None
        now_iso = datetime.now(timezone.utc).isoformat()
        if existing is not None:
            previous_date = str(existing.get("data", "")).strip()
            previous_hour = str(existing.get("hora", existing.get("horario", ""))).strip()
            if (
                previous_date != appointment_date
                or previous_hour != hour
                or status in {"reagendado", "reagendada"}
            ):
                history = list(existing.get("historicoReagendamentos") or [])
                history.append(
                    {
                        "dataAnterior": previous_date,
                        "horaAnterior": previous_hour,
                        "clinicaIdAnterior": existing.get("clinicaId", existing.get("clinica_id")),
                        "novaData": appointment_date,
                        "novaHora": hour,
                        "clinicaIdNova": actual_clinic_id,
                        "motivo": str(
                            payload.get("motivoReagendamento")
                            or payload.get("motivo")
                            or ""
                        ).strip()[:500],
                        "alteradoPor": actor.get("id") if actor else None,
                        "alteradoEm": now_iso,
                    }
                )
                appointment["historicoReagendamentos"] = history
        if status in {"recusado", "recusada"} and payload.get("motivoRecusa") is not None:
            appointment["motivoRecusa"] = str(payload.get("motivoRecusa") or "").strip()[:500]
        if status in {"cancelado", "cancelada"} and payload.get("motivoCancelamento") is not None:
            appointment["motivoCancelamento"] = str(payload.get("motivoCancelamento") or "").strip()[:500]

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
                "criadoEm": (
                    (existing or {}).get("criadoEm")
                    or appointment.get("criadoEm")
                    or now_iso
                ),
                "atualizadoEm": now_iso,
            }
        )
        # Agendamento demonstrativo: separado de consultas reais; sem confirmação real.
        is_demo_booking = bool(
            is_demo_professional(doctor)
            or is_demo_professional(patient)
            or appointment.get("isDemo") is True
            or appointment.get("is_demo") is True
        )
        # Marcado como demonstrativo; `isDemo` forte só quando explicitamente pedido.
        appointment["is_demo"] = is_demo_booking
        appointment["demonstrativo"] = is_demo_booking
        if is_demo_booking:
            appointment["origem"] = "demo"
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
        # Notificações internas (nunca externas). Consultas explicitamente
        # demonstrativas não geram notificações; nenhum envio real é feito.
        if (
            appointment.get("isDemo") is True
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
            if status in {"recusado", "recusada"}:
                event = "recusa"
                reason = str(appointment.get("motivoRecusa") or "").strip()
                reason_suffix = f" Motivo: {reason}" if reason else ""
                patient_title = "Solicitação recusada"
                patient_message = (
                    f"O profissional não poderá atender sua solicitação em {date} às {hour}.{reason_suffix} "
                    "Você pode escolher outro horário ou profissional."
                )
                professional_title = "Solicitação recusada"
                professional_message = (
                    f"A solicitação de {patient.get('nome')} em {date} às {hour} foi recusada."
                )
            elif status in {"cancelado", "cancelada"}:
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
            if event == "reagendamento":
                idempotency_key = (
                    f"appointment:{appointment_id}:{event}:"
                    f"{date}:{hour}:{recipient_id}"
                )
            else:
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
                    "categoria": event,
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

    def _linked_clinic_ids(self, doctor):
        ids = []
        for field in ("clinicaId", "clinicaIds", "clinicasIds", "clinicId"):
            value = doctor.get(field)
            if isinstance(value, list):
                ids.extend(value)
            elif value not in (None, "", 0):
                ids.append(value)
        raw = doctor.get("clinicas")
        if isinstance(raw, list):
            ids.extend(raw)
        out = []
        for item in ids:
            if isinstance(item, dict):
                item = item.get("id", item.get("_id"))
            key = str(as_id(item))
            if item not in (None, "", 0) and key not in out:
                out.append(key)
        return out

    def is_slot_available(
        self,
        doctor_id,
        date,
        hour,
        clinic_id=None,
        exclude_appointment_id=None,
        modality=None,
    ):
        if not date or not hour:
            return False
        doctor = self._find_related("medicos", doctor_id)
        if (
            doctor is None
            or normalize_text(doctor.get("status")) != "ativo"
            or is_hidden_professional(doctor)
        ):
            return False
        if modality and not _doctor_offers(doctor, modality):
            return False
        slot = self._slot_context(doctor, date, hour, clinic_id=clinic_id, modality=modality)
        if slot is None:
            return False
        return self._slot_is_available_in_appointments(
            doctor_id,
            date,
            hour,
            slot["duracaoMinutos"],
            self.repository.get_all("agendamentos"),
            exclude_appointment_id=exclude_appointment_id,
        )

    def _slot_is_available_in_appointments(
        self,
        doctor_id,
        date,
        hour,
        duration,
        appointments,
        exclude_appointment_id=None,
    ):
        start = self._minute_of_day(hour)
        end = start + duration
        for appointment in appointments:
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
            booked_duration = appointment.get("duracaoMinutos") or duration
            try:
                booked_duration = int(booked_duration)
            except (TypeError, ValueError):
                booked_duration = duration
            if booked_start < end and booked_start + booked_duration > start:
                return False
        return True

    def get_availability(
        self,
        doctor_id,
        date,
        hours=None,
        clinic_id=None,
        modality=None,
        doctor_record=None,
        appointment_records=None,
        clinics_by_id=None,
    ):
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

        doctor = doctor_record or self._find_related("medicos", doctor_id)
        if doctor is None:
            raise ServiceError("Médico não encontrado", 404)
        if normalize_text(doctor.get("status")) != "ativo" or is_hidden_professional(doctor):
            raise ServiceError("Este profissional não está disponível", 404)

        if clinics_by_id is None:
            clinics_by_id = {
                str(as_id(clinic.get("id"))): clinic
                for clinic in self.repository.get_all("clinicas")
                if clinic.get("id") is not None
            }
        if appointment_records is None:
            appointment_records = self.repository.get_all("agendamentos")

        configured = self._schedule_entries(doctor, clinics_by_id=clinics_by_id)
        if not configured:
            requested = []
        slots = self._scheduled_slots(
            doctor,
            date,
            clinic_id=clinic_id,
            modality=modality,
            clinics_by_id=clinics_by_id,
        )
        registered_slots = (
            self._scheduled_slots(
                doctor,
                date,
                clinic_id=clinic_id,
                include_unavailable=True,
                modality=modality,
                clinics_by_id=clinics_by_id,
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
                            and self._slot_is_available_in_appointments(
                                doctor_id,
                                date,
                                hour,
                                slot["duracaoMinutos"],
                                appointment_records,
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
                    "disponivel": self._slot_is_available_in_appointments(
                        doctor_id,
                        date,
                        slot["hora"],
                        slot["duracaoMinutos"],
                        appointment_records,
                    ),
                    "modalidade": slot.get("modalidade"),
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
        modality=None,
        clinics_by_id=None,
    ):
        parsed_date = self._parse_date(date)
        result = []
        seen = set()
        canonical_modality = _normalize_modality(modality) if modality else None
        weekday_number = str(parsed_date.isoweekday())
        weekday_name = (
            "segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"
        )[parsed_date.weekday()]
        for entry in self._schedule_entries(doctor, clinics_by_id=clinics_by_id):
            entry_clinic = entry.get("clinicaId")
            if clinic_id is not None and str(as_id(entry_clinic)) != str(as_id(clinic_id)):
                continue
            # Modalidade da disponibilidade: entrada sem modalidade herda as do profissional.
            if canonical_modality is not None:
                entry_mods = self._entry_modalities(entry, doctor)
                if canonical_modality not in entry_mods:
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
                        slot_modality = (
                            self._entry_modalities(entry, doctor)[0]
                            if self._entry_modalities(entry, doctor)
                            else DEFAULT_MODALIDADE
                        )
                        if canonical_modality is not None:
                            slot_modality = canonical_modality
                        marker = (hour, str(entry_clinic or ""), slot_modality)
                        if marker not in seen:
                            seen.add(marker)
                            result.append(
                                {
                                    "hora": hour,
                                    "clinicaId": entry_clinic,
                                    "clinicaNome": entry.get("_clinicaNome"),
                                    "duracaoMinutos": duration,
                                    "fim": slot_end.strftime("%H:%M"),
                                    "modalidade": slot_modality,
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

    def _schedule_entries(self, doctor, clinics_by_id=None):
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

        raw_clinic_ids = doctor.get("clinicaIds") or doctor.get("clinicasIds") or []
        if not isinstance(raw_clinic_ids, list):
            raw_clinic_ids = [raw_clinic_ids]
        clinic_ids = list(raw_clinic_ids)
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
            # entrada de atendimento online (sem clínica) nunca é ambígua.
            if (
                clinic_ids
                and len(clinic_ids) > 1
                and entry_clinic is None
                and ONLINE not in self._entry_modalities(entry, doctor)
            ):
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
            entry["clinicaId"] = entry_clinic
            if entry_clinic is not None:
                clinic = (
                    clinics_by_id.get(str(as_id(entry_clinic)))
                    if clinics_by_id is not None
                    else self._find_related("clinicas", entry_clinic)
                )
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
        modality=None,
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
                    modality=modality,
                )
                if item["hora"] == hour
            ),
            None,
        )
        return slot

    @staticmethod
    def _entry_modalities(entry, doctor):
        """Modalidades canônicas de uma entrada de agenda (herda as do profissional)."""
        explicit = []
        for field in ("modalidade", "modalidades"):
            value = entry.get(field)
            if isinstance(value, list):
                explicit.extend(value)
            elif value not in (None, ""):
                explicit.append(value)
        normalized = []
        for item in explicit:
            canonical = _normalize_modality(item)
            if canonical and canonical not in normalized:
                normalized.append(canonical)
        if normalized:
            return normalized
        return _doctor_modalities(doctor)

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

    def _validate_date_and_time(self, date, hour, allow_past=False):
        parsed_date = self._parse_date(date)
        if not allow_past and parsed_date < calendar_date.today():
            raise ServiceError("A data do agendamento não pode estar no passado", 400)
        if not isinstance(hour, str) or not TIME_PATTERN.fullmatch(hour):
            raise ServiceError("Horário inválido; use HH:MM", 400)

    def reschedule_appointment(self, appointment_id, payload, actor=None):
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        if not isinstance(payload, dict):
            raise ServiceError("Os dados do reagendamento devem ser um objeto JSON", 400)
        existing = next(
            (
                item for item in self.repository.get_all("agendamentos")
                if str(item.get("id")) == str(appointment_id)
            ),
            None,
        )
        if existing is None:
            raise ServiceError("Agendamento não encontrado", 404)
        self._authorize_appointment(existing, actor)
        current_status = normalize_text(existing.get("status", "pendente_confirmacao"))
        if current_status in {"cancelado", "cancelada", "recusado", "recusada", "concluido", "concluida", "completed"}:
            raise ServiceError(
                "Não é possível reagendar uma consulta já finalizada, recusada ou cancelada",
                409,
            )
        new_date = str(payload.get("data", "")).strip()
        new_hour = str(payload.get("hora", payload.get("horario", ""))).strip()
        if not new_date or not new_hour:
            raise ServiceError("Informe a nova data e o novo horário para reagendar", 400)
        new_clinic_id = payload.get(
            "clinicaId",
            existing.get("clinicaId", existing.get("clinica_id")),
        )
        reason = str(payload.get("motivo") or payload.get("motivoReagendamento") or "").strip()[:500]
        updated, status_code = self.save_appointment(
            {
                "data": new_date,
                "hora": new_hour,
                **({"clinicaId": new_clinic_id} if new_clinic_id is not None else {}),
                "status": "reagendado",
                "motivoReagendamento": reason,
            },
            appointment_id=appointment_id,
            require_existing=True,
            actor=actor,
        )
        return updated, status_code

    def get_professional_summary(
        self,
        actor,
        period="mes",
        date_from=None,
        date_to=None,
    ):
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        if user_role(actor) != "medico":
            raise ServiceError("Resumo disponível somente para profissionais", 403)
        doctor = next(
            (
                item for item in self.repository.get_all("medicos")
                if owns_profile(item, actor)
            ),
            None,
        )
        if doctor is None:
            raise ServiceError("Perfil profissional não encontrado", 404)

        period_mode = str(period or "mes").strip().casefold()
        if period_mode not in {"semana", "mes", "personalizado"}:
            raise ServiceError("Período de relatório inválido; use semana, mes ou personalizado", 400)

        today = calendar_date.today()
        today_iso = today.isoformat()
        tomorrow = today + timedelta(days=1)
        tomorrow_iso = tomorrow.isoformat()
        month_prefix = today_iso[:7]

        if period_mode == "semana":
            week_start = today - timedelta(days=today.weekday())
            week_end = week_start + timedelta(days=6)
            report_start, report_end = week_start, week_end
        elif period_mode == "mes":
            month_start = today.replace(day=1)
            next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
            month_end = next_month - timedelta(days=1)
            report_start, report_end = month_start, month_end
        else:
            if not date_from or not date_to:
                raise ServiceError(
                    "Informe dataInicial e dataFinal para período personalizado", 400
                )
            report_start = self._parse_date(str(date_from).strip())
            report_end = self._parse_date(str(date_to).strip())
            if report_end < report_start:
                raise ServiceError("A data final deve ser igual ou posterior à inicial", 400)
            if (report_end - report_start).days > 366:
                raise ServiceError("O período personalizado não pode ultrapassar 366 dias", 400)

        doctor_id = as_id(doctor.get("id"))
        doctor_id_str = str(doctor_id)
        patients_by_id = {
            str(as_id(item.get("id"))): item
            for item in self.repository.get_all("pacientes")
        }
        clinics_by_id = {
            str(as_id(item.get("id"))): item
            for item in self.repository.get_all("clinicas")
        }
        real_appointments = [
            record
            for record in self.repository.get_all("agendamentos")
            if str(as_id(record.get("medicoId", record.get("medico_id")))) == doctor_id_str
            and record.get("isDemo") is not True
        ]

        pending_statuses = {"pendente", "pendente_confirmacao", "agendado"}
        confirmed_statuses = {"confirmado", "confirmada"}
        rescheduled_statuses = {"reagendado", "reagendada"}
        cancelled_statuses = {"cancelado", "cancelada", "cancelled"}
        refused_statuses = {"recusado", "recusada"}
        completed_statuses = {"concluido", "concluida", "completed"}

        def enrich(appt):
            pid = str(as_id(appt.get("pacienteId", appt.get("paciente_id"))))
            cid = str(as_id(appt.get("clinicaId", appt.get("clinica_id"))))
            patient = patients_by_id.get(pid, {})
            clinic = clinics_by_id.get(cid, {})
            item = normalize_appointment(appt)
            item["pacienteNome"] = patient.get("nome") or appt.get("pacienteNome") or "Paciente"
            item["clinicaNome"] = clinic.get("nome") or clinic.get("name") or appt.get("clinicaNome")
            item["modalidade"] = _normalize_modality(appt.get("modalidade")) or DEFAULT_MODALIDADE
            item["duracaoMinutos"] = appt.get("duracaoMinutos") or 30
            return item

        today_appts = []
        month_appts = []
        pending_appts = []
        refused_appts = []
        upcoming_candidates = []
        now_dt = datetime.now()
        now_pair = (today_iso, now_dt.strftime("%H:%M"))

        for appt in real_appointments:
            appt_date = str(appt.get("data", ""))[:10]
            appt_hour = str(appt.get("hora", appt.get("horario", "")))
            st = normalize_text(appt.get("status", "pendente_confirmacao"))
            if appt_date == today_iso:
                today_appts.append(appt)
            if appt_date.startswith(month_prefix):
                month_appts.append(appt)
            if st in pending_statuses:
                pending_appts.append(appt)
            if st in refused_statuses:
                refused_appts.append(appt)
            if (
                st not in (cancelled_statuses | refused_statuses | completed_statuses)
                and (appt_date, appt_hour) >= now_pair
            ):
                upcoming_candidates.append(appt)

        upcoming_candidates.sort(
            key=lambda item: (str(item.get("data", "")), str(item.get("hora", "")))
        )
        next_appt = enrich(upcoming_candidates[0]) if upcoming_candidates else None

        def count_slots_for_day(day_iso):
            scheduled = self._scheduled_slots(doctor, day_iso)
            free = 0
            occupied = 0
            for slot in scheduled:
                if self.is_slot_available(
                    doctor_id,
                    day_iso,
                    slot["hora"],
                    clinic_id=slot.get("clinicaId"),
                ):
                    free += 1
                else:
                    occupied += 1
            return scheduled, free, occupied

        def blocks_for_day(day_iso):
            result = []
            agenda = doctor.get("agenda")
            owners = []
            if isinstance(agenda, dict):
                owners.append(agenda)
                for key in ("porClinica", "agendas"):
                    entries = agenda.get(key)
                    if isinstance(entries, list):
                        owners.extend(item for item in entries if isinstance(item, dict))
            elif isinstance(agenda, list):
                owners.extend(item for item in agenda if isinstance(item, dict))
            for owner in owners:
                for block in owner.get("bloqueios", []) or []:
                    if isinstance(block, dict) and str(block.get("data", ""))[:10] == day_iso:
                        result.append(
                            {
                                "id": block.get("id"),
                                "data": day_iso,
                                "inicio": block.get("inicio"),
                                "fim": block.get("fim"),
                                "motivo": block.get("motivo") or "Horário bloqueado",
                                "categoria": block.get("categoria") or "indisponibilidade_temporaria",
                            }
                        )
            return result

        today_scheduled, today_free_count, today_occupied_count = count_slots_for_day(today_iso)
        today_blocks = blocks_for_day(today_iso)
        tomorrow_scheduled, tomorrow_free_count, _ = count_slots_for_day(tomorrow_iso)

        next_available_day = None
        for offset in range(0, 31):
            candidate_iso = (today + timedelta(days=offset)).isoformat()
            _, free_count, _ = count_slots_for_day(candidate_iso)
            if free_count > 0:
                next_available_day = {
                    "data": candidate_iso,
                    "horariosDisponiveis": free_count,
                }
                break

        timeline = []
        for appt in today_appts:
            enriched = enrich(appt)
            timeline.append(
                {
                    "tipo": "consulta",
                    "hora": enriched.get("hora", ""),
                    "fim": None,
                    "id": enriched.get("id"),
                    "titulo": enriched.get("pacienteNome"),
                    "subtitulo": f"{enriched.get('modalidade', 'presencial')} · {enriched.get('clinicaNome') or 'Atendimento'}",
                    "status": enriched.get("status"),
                    "consulta": enriched,
                }
            )
        for blk in today_blocks:
            timeline.append(
                {
                    "tipo": "bloqueio",
                    "hora": blk.get("inicio", ""),
                    "fim": blk.get("fim", ""),
                    "id": blk.get("id"),
                    "titulo": blk.get("motivo") or "Horário bloqueado",
                    "subtitulo": f"Bloqueio ({blk.get('inicio')}–{blk.get('fim')})",
                    "status": "bloqueado",
                }
            )
        timeline.sort(key=lambda item: (str(item.get("hora", "")), item.get("tipo") == "consulta"))

        today_active_or_done = [
            item for item in today_appts
            if normalize_text(item.get("status")) not in (cancelled_statuses | refused_statuses)
        ]
        today_summary = {
            "data": today_iso,
            "total": len(today_active_or_done),
            "concluidas": sum(
                normalize_text(item.get("status")) in completed_statuses for item in today_appts
            ),
            "pendentes": sum(
                normalize_text(item.get("status")) in pending_statuses for item in today_appts
            ),
            "confirmadas": sum(
                normalize_text(item.get("status")) in confirmed_statuses for item in today_appts
            ),
            "reagendadas": sum(
                normalize_text(item.get("status")) in rescheduled_statuses for item in today_appts
            ),
            "canceladas": sum(
                normalize_text(item.get("status")) in cancelled_statuses for item in today_appts
            ),
            "horariosDisponiveis": today_free_count,
            "horariosOcupados": today_occupied_count,
            "bloqueios": len(today_blocks),
            "timeline": timeline,
        }

        month_summary = {
            "referencia": month_prefix,
            "total": len(month_appts),
            "concluidas": sum(
                normalize_text(item.get("status")) in completed_statuses for item in month_appts
            ),
            "canceladas": sum(
                normalize_text(item.get("status")) in cancelled_statuses for item in month_appts
            ),
            "recusadas": sum(
                normalize_text(item.get("status")) in refused_statuses for item in month_appts
            ),
            "reagendamentos": sum(
                normalize_text(item.get("status")) in rescheduled_statuses
                or bool(item.get("historicoReagendamentos"))
                for item in month_appts
            ),
        }

        insights = []
        if today_summary["total"] > 0:
            insights.append(
                f"Você tem {today_summary['total']} consulta(s) prevista(s) para hoje "
                f"({today_summary['concluidas']} concluída(s) e {today_summary['pendentes']} pendente(s))."
            )
        else:
            insights.append("Você não possui atendimentos agendados para hoje.")
        if pending_appts:
            insights.append(
                f"Existem {len(pending_appts)} solicitação(ões) aguardando sua confirmação."
            )
        if next_appt:
            if next_appt.get("data") == today_iso:
                insights.append(
                    f"Sua próxima consulta é hoje às {next_appt.get('hora')} com {next_appt.get('pacienteNome')}."
                )
            else:
                insights.append(
                    f"Sua próxima consulta é em {next_appt.get('data')} às {next_appt.get('hora')} com {next_appt.get('pacienteNome')}."
                )
        if tomorrow_free_count > 0:
            insights.append(
                f"Sua agenda de amanhã possui {tomorrow_free_count} horário(s) disponível(is)."
            )
        elif next_available_day:
            insights.append(
                f"Seu próximo dia com disponibilidade é {next_available_day['data']} ({next_available_day['horariosDisponiveis']} horário(s))."
            )
        if month_summary["reagendamentos"] > 0:
            insights.append(
                f"{month_summary['reagendamentos']} consulta(s) teve(tiveram) reagendamento neste mês."
            )
        if month_summary["canceladas"] > 0:
            insights.append(
                f"{month_summary['canceladas']} cancelamento(s) registrado(s) neste mês."
            )

        report_start_iso = report_start.isoformat()
        report_end_iso = report_end.isoformat()
        report_appts = [
            item for item in real_appointments
            if report_start_iso <= str(item.get("data", ""))[:10] <= report_end_iso
        ]
        attended_minutes = sum(
            int(item.get("duracaoMinutos") or 30)
            for item in report_appts
            if normalize_text(item.get("status")) in (completed_statuses | confirmed_statuses | rescheduled_statuses)
        )
        total_slots_period = 0
        occupied_slots_period = 0
        cursor = report_start
        # Cap slot computation at 90 days for performance
        if (report_end - report_start).days <= 90:
            while cursor <= report_end:
                day_iso = cursor.isoformat()
                scheduled = self._scheduled_slots(doctor, day_iso, include_unavailable=True)
                for slot in scheduled:
                    if not self._is_blocked(
                        [b for b in blocks_for_day(day_iso)],
                        day_iso,
                        self._minute_of_day(slot["hora"]),
                        self._minute_of_day(slot["hora"]) + (slot.get("duracaoMinutos") or 30),
                    ):
                        total_slots_period += 1
                cursor += timedelta(days=1)
        occupied_slots_period = sum(
            1
            for item in report_appts
            if normalize_text(item.get("status")) not in (cancelled_statuses | refused_statuses)
        )
        occupancy_pct = (
            round(min(100.0, (occupied_slots_period / total_slots_period) * 100), 1)
            if total_slots_period > 0
            else 0.0
        )

        return {
            "hoje": today_summary,
            "solicitacoes": {
                "novas": len(pending_appts),
                "pendentesConfirmacao": len(pending_appts),
                "aguardandoResposta": len(pending_appts),
                "recusadas": len(refused_appts),
            },
            "proximaConsulta": next_appt,
            "agenda": {
                "horariosDisponiveisHoje": today_free_count,
                "horariosOcupadosHoje": today_occupied_count,
                "periodosBloqueadosHoje": len(today_blocks),
                "horariosDisponiveisAmanha": tomorrow_free_count,
                "proximoDiaDisponivel": next_available_day,
            },
            "mes": month_summary,
            "mensagensInteligentes": insights,
            "relatorio": {
                "periodo": period_mode,
                "dataInicial": report_start_iso,
                "dataFinal": report_end_iso,
                "totalAtendimentos": len(report_appts),
                "concluidas": sum(
                    normalize_text(item.get("status")) in completed_statuses for item in report_appts
                ),
                "canceladas": sum(
                    normalize_text(item.get("status")) in cancelled_statuses for item in report_appts
                ),
                "recusadas": sum(
                    normalize_text(item.get("status")) in refused_statuses for item in report_appts
                ),
                "pendentes": sum(
                    normalize_text(item.get("status")) in pending_statuses for item in report_appts
                ),
                "confirmadas": sum(
                    normalize_text(item.get("status")) in confirmed_statuses for item in report_appts
                ),
                "reagendadas": sum(
                    normalize_text(item.get("status")) in rescheduled_statuses for item in report_appts
                ),
                "horasAtendimento": round(attended_minutes / 60.0, 1),
                "slotsDisponiveisTotais": total_slots_period,
                "slotsOcupados": occupied_slots_period,
                "taxaOcupacaoPercentual": occupancy_pct,
            },
        }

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
