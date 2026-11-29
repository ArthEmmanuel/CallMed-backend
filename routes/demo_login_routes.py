from flask import Blueprint, current_app, jsonify

from services.demo_accounts import (
    DEMO_LOGIN_CREDENTIALS,
    DEMO_LOGIN_FALLBACK_CREDENTIALS,
)
from services.errors import ServiceError


def create_demo_login_blueprint():
    blueprint = Blueprint("demo_login", __name__)

    @blueprint.post("/api/demo-login/<role>")
    def demo_login(role):
        credentials = DEMO_LOGIN_CREDENTIALS.get(role)
        fallback = DEMO_LOGIN_FALLBACK_CREDENTIALS.get(role)
        if credentials is None and fallback is None:
            raise ServiceError("Perfil de demonstração inválido", 404)
        auth_service = current_app.extensions["auth_service"]
        failure = None
        for candidate in (credentials, fallback):
            if candidate is None:
                continue
            try:
                return jsonify(auth_service.login(*candidate))
            except ServiceError as error:
                failure = error
        raise failure

    return blueprint
