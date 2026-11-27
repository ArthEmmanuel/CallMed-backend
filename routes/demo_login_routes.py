from flask import Blueprint, current_app, jsonify

from services.demo_accounts import DEMO_LOGIN_CREDENTIALS
from services.errors import ServiceError


def create_demo_login_blueprint():
    blueprint = Blueprint("demo_login", __name__)

    @blueprint.post("/api/demo-login/<role>")
    def demo_login(role):
        credentials = DEMO_LOGIN_CREDENTIALS.get(role)
        if credentials is None:
            raise ServiceError("Perfil de demonstração inválido", 404)
        return jsonify(current_app.extensions["auth_service"].login(*credentials))

    return blueprint
