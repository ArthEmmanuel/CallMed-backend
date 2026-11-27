import os

from app import create_app
from routes.demo_login_routes import create_demo_login_blueprint
from test_backend import InMemoryRepository


def add_demo_login_route(app):
    if "demo_login" not in app.blueprints:
        app.register_blueprint(create_demo_login_blueprint())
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
            "DEMO_LOGIN_ENABLED": False,
        },
    )

    return add_demo_login_route(app)
