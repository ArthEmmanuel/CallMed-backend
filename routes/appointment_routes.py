from flask import Blueprint

from auth import token_required


def create_appointment_blueprint(controller):
    blueprint = Blueprint("appointments", __name__)
    blueprint.add_url_rule(
        "/api/agenda/calendario",
        "calendar_agenda",
        token_required(controller.calendar_agenda),
        methods=["GET"],
    )
    blueprint.add_url_rule(
        "/api/agenda/bloqueios",
        "calendar_block",
        token_required(controller.calendar_block),
        methods=["POST"],
    )
    blueprint.add_url_rule(
        "/api/agenda/bloqueios/<int:block_id>",
        "calendar_block_by_id",
        token_required(controller.calendar_block_by_id),
        methods=["DELETE"],
    )
    blueprint.add_url_rule(
        "/api/profissional/resumo",
        "professional_summary",
        token_required(controller.professional_summary),
        methods=["GET"],
    )
    blueprint.add_url_rule(
        "/api/profissional/pacientes",
        "professional_patients",
        token_required(controller.professional_patients),
        methods=["GET"],
    )
    blueprint.add_url_rule(
        "/api/profissional/pacientes/<int:patient_id>",
        "professional_patient_detail",
        token_required(controller.professional_patient_detail),
        methods=["GET"],
    )
    blueprint.add_url_rule(
        "/api/agendamentos",
        "appointments_collection",
        token_required(controller.appointments_collection),
        methods=["GET", "POST"],
    )
    blueprint.add_url_rule(
        "/api/agendamentos/<string:appointment_id>",
        "appointment_by_id",
        token_required(controller.appointment_by_id),
        methods=["GET", "PUT", "DELETE"],
    )
    blueprint.add_url_rule(
        "/api/agendamentos/<string:appointment_id>/reagendar",
        "reschedule_appointment",
        token_required(controller.reschedule_appointment),
        methods=["POST"],
    )
    blueprint.add_url_rule(
        "/api/agenda",
        "legacy_agenda",
        token_required(controller.legacy_agenda),
        methods=["GET", "POST"],
    )
    blueprint.add_url_rule(
        "/api/agenda/<string:appointment_id>",
        "delete_appointment",
        token_required(controller.delete_appointment),
        methods=["DELETE"],
    )
    return blueprint
