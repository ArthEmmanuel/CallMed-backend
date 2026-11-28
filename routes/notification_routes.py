from flask import Blueprint

from auth import token_required


def create_notification_blueprint(controller):
    blueprint = Blueprint("notifications", __name__)
    blueprint.add_url_rule(
        "/api/notificacoes",
        "notifications_collection",
        token_required(controller.notifications_collection),
        methods=["GET", "PUT"],
    )
    blueprint.add_url_rule(
        "/api/notificacoes/nao-lidas",
        "notifications_unread",
        token_required(controller.notifications_unread),
        methods=["GET"],
    )
    blueprint.add_url_rule(
        "/api/notificacoes/<int:notification_id>/lida",
        "notification_by_id",
        token_required(controller.notification_by_id),
        methods=["PATCH"],
    )
    return blueprint
