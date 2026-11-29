from flask import Blueprint, current_app, jsonify


def create_system_blueprint(controller):
    blueprint = Blueprint("system", __name__)
    blueprint.add_url_rule("/api/health", "health", controller.health, methods=["GET"])
    blueprint.add_url_rule(
        "/api/healthz", "healthz", controller.healthz, methods=["GET"]
    )

    @blueprint.get("/api/public-config")
    def public_config():
        """Configuração não sigilosa necessária antes do login."""
        return jsonify(
            {
                "demoLoginEnabled": bool(
                    current_app.config.get("DEMO_LOGIN_ENABLED")
                )
            }
        )

    return blueprint
