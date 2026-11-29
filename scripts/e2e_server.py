import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app
from services.demo_fixtures import seed_in_memory
from test_backend import InMemoryRepository


repository = InMemoryRepository()
seed_in_memory(repository)
app = create_app(
    repository=repository,
    config_overrides={
        "SECRET_KEY": "e2e-callmed-test-secret",
        "TOKEN_MAX_AGE_SECONDS": 3600,
        "DEMO_LOGIN_ENABLED": False,
        "CORS_ORIGINS": ["http://127.0.0.1:5173"],
        "AI_PROVIDER": "rules",
    },
)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5055, debug=False)
