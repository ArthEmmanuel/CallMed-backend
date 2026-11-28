from datetime import datetime, timezone
import re
import unicodedata

from repositories.data_repository import DataRepository
from services.authorization import is_admin, user_role
from services.appointment_service import AppointmentService
from services.errors import ServiceError
from services.helpers import (
    as_id,
    deduplicate_demo_doctors,
    normalize_text,
    owns_profile,
)
from services.triage_rules import (
    URGENT_RESPONSE,
    detect_urgent_signals,
    suggest_registered_specialties,
)


MATCH_SPECIALTY_RULES = {
    "cardiologia": [
        "cardiologia",
        "coracao",
        "pressao",
        "dor no peito",
        "palpitacao",
        "palpitacoes",
        "falta de ar",
        "arritmia",
        "taquicardia",
    ],
    "dermatologia": ["dermatologia", "pele", "mancha", "coceira", "erupcao", "acne"],
    "pediatria": ["pediatria", "crianca", "bebe", "infantil", "febre infantil"],
    "ortopedia": [
        "ortopedia",
        "osso",
        "fratura",
        "joelho",
        "coluna",
        "ombro",
        "entorse",
    ],
    "oftalmologia": [
        "oftalmologia",
        "olho",
        "visao",
        "miopia",
        "vista",
        "conjuntivite",
    ],
    "psiquiatria": ["psiquiatria", "ansiedade", "depressao", "estresse", "insonia"],
    "ginecologia": ["ginecologia", "menstruacao", "gravidez", "gestacao"],
    "otorrinolaringologia": [
        "otorrino",
        "garganta",
        "nariz",
        "ouvido",
        "sinusite",
        "otite",
    ],
    "neurologia": [
        "neurologia",
        "dor de cabeca",
        "enxaqueca",
        "tontura",
        "formigamento",
    ],
    "endocrinologia": ["endocrinologia", "diabetes", "hormonal", "tireoide"],
    "urologia": ["urologia", "urina", "urinario", "rim", "prostata", "calculo renal"],
    "alergologia": ["alergologia", "alergia", "asma", "rinite alergica", "dermatite"],
    "nutrologia": [
        "nutrologia",
        "alimentacao",
        "nutricao",
        "peso",
        "obesidade",
        "dieta",
    ],
    "geriatria": ["geriatria", "idoso", "envelhecimento", "quedas", "memoria"],
    "clinica geral": [
        "febre",
        "gripe",
        "resfriado",
        "dor",
        "mal estar",
        "cansaco",
        "rotina",
        "checkup",
    ],
}


def _normalize_match_text(value):
    normalized = normalize_text(value)
    return "".join(
        character
        for character in unicodedata.normalize("NFKD", normalized)
        if not unicodedata.combining(character)
    )


class MatchmakingService:
    def __init__(self, repository: DataRepository, appointments: AppointmentService):
        self.repository = repository
        self.appointments = appointments

    def build_response(
        self,
        patient_id,
        need,
        symptoms=None,
        date=None,
        hour=None,
        actor=None,
        triage_id=None,
        specialty=None,
    ):
        triage = None
        triage_data = {}
        if triage_id == "":
            triage_id = None
        if specialty is not None and not isinstance(specialty, str):
            raise ServiceError("A especialidade selecionada é inválida", 400)
        if triage_id is not None:
            triage = self.repository.get_by_id("triagens", triage_id)
            if triage is None:
                raise ServiceError("Pré-triagem não encontrada", 404)
            if triage.get("estado") == "urgent_referral":
                raise ServiceError(
                    "A pré-triagem indicou possível urgência. "
                    + URGENT_RESPONSE,
                    409,
                )
            if triage.get("estado") != "pending_matchmaking":
                raise ServiceError(
                    "Conclua e confirme a pré-triagem antes de buscar "
                    "profissionais",
                    409,
                )
            if actor and not is_admin(actor):
                if (
                    user_role(actor) != "paciente"
                    or str(triage.get("usuarioId")) != str(actor.get("id"))
                ):
                    raise ServiceError("Acesso não autorizado", 403)
            triage_patient_id = as_id(triage.get("pacienteId"))
            if patient_id is not None and as_id(patient_id) != triage_patient_id:
                raise ServiceError("Acesso não autorizado", 403)
            patient_id = triage_patient_id
            triage_data = triage.get("dados") or {}
            need = triage_data.get("queixa_principal") or need
            symptoms = [
                triage_data.get("queixa_principal"),
                *(
                    triage_data.get("sintomas_associados")
                    if isinstance(
                        triage_data.get("sintomas_associados"), list
                    )
                    else []
                ),
            ]
        elif specialty:
            raise ServiceError(
                "A especialidade selecionada exige uma pré-triagem",
                400,
            )

        if not isinstance(need, str) or not need.strip():
            raise ServiceError("necessidade é obrigatória", 400)
        if (date is None) != (hour is None):
            raise ServiceError(
                "Informe a data e o horário juntos para verificar disponibilidade",
                400,
            )
        if date is not None:
            if not isinstance(date, str) or not isinstance(hour, str):
                raise ServiceError("Data ou horário inválido", 400)
            date = date.strip()
            hour = hour.strip()
            if not date or not hour:
                raise ServiceError("Data ou horário inválido", 400)

        symptom_terms = (
            symptoms
            if isinstance(symptoms, list)
            else [symptoms]
            if symptoms
            else []
        )
        all_reported_text = " ".join(
            value
            for value in [need, *symptom_terms]
            if isinstance(value, str)
        )
        urgent_alerts = detect_urgent_signals(all_reported_text)
        if urgent_alerts:
            raise ServiceError(URGENT_RESPONSE, 409)

        patients = self.repository.get_all("pacientes")
        patient_id = as_id(patient_id)
        patient = next(
            (item for item in patients if as_id(item.get("id")) == patient_id),
            None,
        )
        if patient is None:
            raise ServiceError("Paciente não encontrado", 404)
        if actor and not is_admin(actor):
            owns_patient = owns_profile(patient, actor)
            if str(actor.get("tipo", "")).casefold() != "paciente" or not owns_patient:
                raise ServiceError("Acesso não autorizado", 403)

        all_doctors = deduplicate_demo_doctors(
            self.repository.get_all("medicos")
        )
        active_doctors = [
            doctor
            for doctor in all_doctors
            if normalize_text(doctor.get("status", "ativo")) == "ativo"
            and isinstance(doctor.get("nome"), str)
            and doctor["nome"].strip()
            and isinstance(doctor.get("especialidade"), str)
            and doctor["especialidade"].strip()
            and doctor.get("id") is not None
        ]
        active_catalog = [
            item
            for item in self.repository.get_all("especialidades")
            if normalize_text(item.get("status", "ativo")) == "ativo"
        ]
        registered_by_name = {}
        for item in active_catalog:
            name = item.get("nome") or item.get("name") or item.get("especialidade")
            if isinstance(name, str) and name.strip():
                registered_by_name.setdefault(
                    _normalize_match_text(name), name.strip()
                )
        for doctor in active_doctors:
            name = doctor["especialidade"].strip()
            registered_by_name.setdefault(
                _normalize_match_text(name), name
            )

        if triage is not None:
            specialty_suggestions = suggest_registered_specialties(
                triage_data.get("categorias", ["geral"]),
                active_catalog,
                active_doctors,
            )["sugeridas_preliminarmente"]
            if specialty:
                normalized_selection = _normalize_match_text(specialty)
                selected = next(
                    (
                        item
                        for item in specialty_suggestions
                        if _normalize_match_text(item) == normalized_selection
                    ),
                    None,
                )
                if selected is None:
                    raise ServiceError(
                        "A especialidade selecionada não está entre as "
                        "opções confirmadas pela pré-triagem",
                        400,
                    )
                specialty_suggestions = [selected]
            matched_specialties = [
                (name, rank)
                for rank, name in enumerate(specialty_suggestions)
            ]
        else:
            matched_specialties = []
            for name, _ in self._get_specialty_matches(need, symptom_terms):
                registered_name = registered_by_name.get(
                    _normalize_match_text(name)
                )
                if registered_name:
                    matched_specialties.append(
                        (registered_name, len(matched_specialties))
                    )
            specialty_suggestions = [name for name, _ in matched_specialties]

        specialty_rank = {
            _normalize_match_text(name): rank
            for rank, (name, _) in enumerate(matched_specialties)
        }
        doctors = []
        for doctor in active_doctors:
            doctor_specialty = _normalize_match_text(doctor["especialidade"])
            matching_specialty = next(
                (
                    name
                    for name, _ in matched_specialties
                    if _normalize_match_text(name) == doctor_specialty
                ),
                None,
            )
            if matching_specialty is None:
                continue
            availability_checked = bool(date and hour)
            available = None
            if availability_checked:
                availability = self.appointments.get_availability(
                    doctor.get("id"), date, [hour]
                )
                available = availability["horarios"][0]["disponivel"]
                if not available:
                    continue
            doctors.append(
                {
                    "id": doctor.get("id"),
                    "nome": doctor.get("nome"),
                    "especialidade": doctor.get("especialidade"),
                    "crm": doctor.get("crm"),
                    "telefone": doctor.get("telefone"),
                    "correspondencia": {
                        "especialidade": matching_specialty,
                        "tipo": "exata",
                    },
                    "disponibilidade": {
                        "verificada": availability_checked,
                        "data": date,
                        "hora": hour,
                        "disponivel": available,
                    },
                    "disponivel": available,
                    "prioridade": (
                        "especialidade_e_disponibilidade"
                        if availability_checked
                        else "especialidade"
                    ),
                    **{
                        field: doctor[field]
                        for field in (
                            "fotoUrl",
                            "foto",
                            "avatar",
                            "clinicaNome",
                            "clinica",
                            "localizacao",
                            "cidade",
                            "endereco",
                            "modalidade",
                            "descricao",
                            "biografia",
                            "formacao",
                            "experiencia",
                        )
                        if field in doctor
                        and isinstance(doctor[field], (str, list))
                        and doctor[field] not in ("", [])
                        and (
                            isinstance(doctor[field], str)
                            or all(
                                isinstance(item, str)
                                for item in doctor[field]
                            )
                        )
                    },
                }
            )

        recommendations = sorted(
            doctors,
            key=lambda item: (
                specialty_rank[
                    _normalize_match_text(item["especialidade"])
                ],
                _normalize_match_text(item["nome"]),
            ),
        )[:5]
        if triage is not None:
            matchmaking = triage.get("matchmaking") or {}
            matchmaking["ultimaBusca"] = {
                "especialidadeSelecionada": specialty or None,
                "profissionaisIds": [
                    item["id"] for item in recommendations
                ],
                "data": date,
                "hora": hour,
                "disponibilidadeVerificada": bool(date and hour),
                "criadoEm": datetime.now(timezone.utc).isoformat(),
            }
            triage["matchmaking"] = matchmaking
            triage["atualizadoEm"] = datetime.now(timezone.utc).isoformat()
            self.repository.replace("triagens", triage)
        return {
            "paciente": {"id": patient.get("id"), "nome": patient.get("nome")},
            "necessidade": need,
            "triagem": {
                "id": triage.get("id") if triage else None,
                "sintomas": symptom_terms,
                "especialidades_sugeridas": specialty_suggestions,
                "mensagem": (
                    "As opções são preliminares e foram limitadas às "
                    "especialidades cadastradas. A disponibilidade só é "
                    "verificada quando uma data e um horário são informados; "
                    "isso não substitui a confirmação do profissional."
                ),
            },
            "recomendacoes": recommendations,
        }

    @staticmethod
    def _get_specialty_matches(need, symptoms=None):
        search_terms = []
        if need:
            search_terms.append(_normalize_match_text(need))
        if symptoms:
            if isinstance(symptoms, str):
                search_terms.append(_normalize_match_text(symptoms))
            else:
                search_terms.extend(_normalize_match_text(item) for item in symptoms)

        all_terms = " ".join(search_terms)
        matches = []
        for specialty, keywords in MATCH_SPECIALTY_RULES.items():
            hits = 0
            for keyword in keywords:
                normalized_keyword = _normalize_match_text(keyword)
                if re.search(
                    rf"(?<!\w){re.escape(normalized_keyword)}(?!\w)",
                    all_terms,
                ):
                    hits += 1
            if hits:
                matches.append((specialty, hits))
        return sorted(matches, key=lambda item: item[1], reverse=True)
