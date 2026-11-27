import os
import secrets

from app import create_app
from demo_app import add_demo_login_route
from test_backend import InMemoryRepository


if os.getenv("RENDER") or os.getenv("RENDER_SERVICE_ID"):
    raise RuntimeError("O servidor de demonstração só pode ser executado localmente.")


app = create_app(
    repository=InMemoryRepository(),
    config_overrides={
        "API_HOST": "127.0.0.1",
        "DEBUG": False,
        "SECRET_KEY": os.getenv("SECRET_KEY") or secrets.token_urlsafe(32),
    },
)
add_demo_login_route(app)


if __name__ == "__main__":
    app.run(
        host=app.config["API_HOST"],
        port=app.config["API_PORT"],
        debug=False,
        use_reloader=False,
    )
