from datetime import datetime, timezone

from repositories.data_repository import DataRepository
from services.errors import ServiceError


class NotificationService:
    def __init__(self, repository: DataRepository):
        self.repository = repository

    def list_notifications(self, actor):
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        user_id = str(actor.get("id"))
        notifications = [
            item
            for item in self.repository.get_all("notificacoes")
            if str(item.get("usuarioId")) == user_id
        ]
        notifications.sort(
            key=lambda item: str(item.get("criadoEm", "")),
            reverse=True,
        )
        return notifications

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
