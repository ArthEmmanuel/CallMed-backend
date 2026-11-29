from datetime import date, datetime, timedelta, timezone

from repositories.data_repository import DataRepository
from services.authorization import user_role
from services.errors import ServiceError
from services.helpers import as_id, normalize_text, owns_profile


class NotificationService:
    def __init__(self, repository: DataRepository):
        self.repository = repository

    def list_notifications(self, actor, category=None):
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        if user_role(actor) == "medico":
            self._ensure_professional_reminders(actor)
        user_id = str(actor.get("id"))
        category_filter = str(category or "").strip().casefold()
        notifications = []
        for item in self.repository.get_all("notificacoes"):
            if str(item.get("usuarioId")) != user_id:
                continue
            item_category = str(item.get("categoria") or item.get("tipo") or "geral").strip().casefold()
            if category_filter and item_category != category_filter:
                continue
            enriched = dict(item)
            enriched.setdefault("categoria", item.get("tipo") or "geral")
            notifications.append(enriched)
        notifications.sort(
            key=lambda item: str(item.get("criadoEm", "")),
            reverse=True,
        )
        return notifications

    def _ensure_professional_reminders(self, actor):
        doctor = next(
            (
                item for item in self.repository.get_all("medicos")
                if owns_profile(item, actor)
            ),
            None,
        )
        if doctor is None or doctor.get("isDemo") is True:
            return
        doctor_id = str(as_id(doctor.get("id")))
        today = date.today()
        today_iso = today.isoformat()
        tomorrow_iso = (today + timedelta(days=1)).isoformat()
        existing_keys = {
            item.get("idempotenciaChave")
            for item in self.repository.get_all("notificacoes")
            if item.get("idempotenciaChave")
        }
        patients_by_id = {
            str(as_id(item.get("id"))): item
            for item in self.repository.get_all("pacientes")
        }
        active_statuses = {"confirmado", "confirmada", "reagendado", "reagendada"}
        for appt in self.repository.get_all("agendamentos"):
            if str(as_id(appt.get("medicoId", appt.get("medico_id")))) != doctor_id:
                continue
            if appt.get("isDemo") is True or str(appt.get("dataOrigin", "")).casefold() == "demo":
                continue
            appt_date = str(appt.get("data", ""))[:10]
            if appt_date not in {today_iso, tomorrow_iso}:
                continue
            if normalize_text(appt.get("status")) not in active_statuses:
                continue
            appt_id = appt.get("id")
            idem_key = f"reminder:doctor:{doctor_id}:appt:{appt_id}:{appt_date}"
            if idem_key in existing_keys:
                continue
            existing_keys.add(idem_key)
            patient = patients_by_id.get(
                str(as_id(appt.get("pacienteId", appt.get("paciente_id")))), {}
            )
            patient_name = patient.get("nome") or appt.get("pacienteNome") or "Paciente"
            hour = appt.get("hora", appt.get("horario", ""))
            day_label = "hoje" if appt_date == today_iso else "amanhã"
            numeric_ids = [
                item.get("id")
                for item in self.repository.get_all("notificacoes")
                if isinstance(item.get("id"), int) and not isinstance(item.get("id"), bool)
            ]
            self.repository.insert(
                "notificacoes",
                {
                    "id": max(numeric_ids, default=0) + 1,
                    "usuarioId": actor.get("id"),
                    "tipo": "lembrete",
                    "categoria": "lembrete",
                    "titulo": f"Lembrete de atendimento ({day_label})",
                    "mensagem": f"Atendimento com {patient_name} previsto para {day_label} ({appt_date}) às {hour}.",
                    "referenciaTipo": "agendamento",
                    "referenciaId": appt_id,
                    "lida": False,
                    "lidaEm": None,
                    "criadoEm": datetime.now(timezone.utc).isoformat(),
                    "idempotenciaChave": idem_key,
                },
            )

    def unread_count(self, actor):
        notifications = self.list_notifications(actor)
        return {
            "nao_lidas": sum(
                1 for item in notifications if item.get("lida") is not True
            )
        }

    def mark_read(self, notification_id, actor):
        notification = self.repository.get_by_id(
            "notificacoes", notification_id
        )
        if notification is None:
            raise ServiceError("Notificação não encontrada", 404)
        if str(notification.get("usuarioId")) != str(actor.get("id")):
            raise ServiceError("Acesso não autorizado", 403)
        notification["lida"] = True
        notification["lidaEm"] = datetime.now(timezone.utc).isoformat()
        self.repository.replace("notificacoes", notification)
        return notification

    def mark_all_read(self, actor):
        updated = []
        for notification in self.list_notifications(actor):
            if notification.get("lida") is True:
                continue
            notification["lida"] = True
            notification["lidaEm"] = datetime.now(timezone.utc).isoformat()
            self.repository.replace("notificacoes", notification)
            updated.append(notification)
        return {"marcadas": len(updated)}
