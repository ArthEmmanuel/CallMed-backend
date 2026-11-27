import os

from flask import jsonify

from app import create_app
from test_backend import InMemoryRepository
from services.errors import ServiceError


DEMO_LOGIN_CREDENTIALS = {
    "admin": ("admin@AgendaMed.com", "123456"),
    "doctor": ("altemar@clinica.com", "123456"),
    "patient": ("sabrina@AgendaMed.com", "123456"),
}


def add_demo_login_route(app):
    @app.post("/api/demo-login/<role>")
    def demo_login(role):
        credentials = DEMO_LOGIN_CREDENTIALS.get(role)
        if credentials is None:
            raise ServiceError("Perfil de demonstração inválido", 404)
        return jsonify(app.extensions["auth_service"].login(*credentials))

    return app


def create_demo_app():
    if os.getenv("CALLMED_DEMO_SANDBOX") != "1":
        raise RuntimeError("Ative CALLMED_DEMO_SANDBOX=1 para iniciar o sandbox.")
    if os.getenv("MONGO_URI"):
        raise RuntimeError("O sandbox de demonstração não pode usar MongoDB.")
    if not os.getenv("SECRET_KEY"):
        raise RuntimeError("Configure SECRET_KEY para iniciar o sandbox.")
    if not os.getenv("CORS_ORIGINS"):
        raise RuntimeError("Configure CORS_ORIGINS para iniciar o sandbox.")

    app = create_app(
        repository=InMemoryRepository(),
        config_overrides={
            "API_HOST": "0.0.0.0",
            "DEBUG": False,
            "DATABASE_PROJECT_PATH": None,
            "MONGO_URI": None,
        },
    )

    return add_demo_login_route(app)
