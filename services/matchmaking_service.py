from datetime import datetime, timezone
from math import asin, cos, radians, sin, sqrt
import unicodedata

from repositories.data_repository import DataRepository, GenderFilteredRepository
from services.appointment_service import AppointmentService
from services.authorization import is_admin, user_role
from services.errors import ServiceError
from services.helpers import (
    as_id,
    deduplicate_demo_doctors,
    is_demo_professional,
    is_explicitly_demo,
    is_hidden_professional,
    normalize_text,
    owns_profile,
)
from services.modality import (
    PRESENCIAL,
    ONLINE,
    doctor_modalities as _canonical_doctor_modalities,
    normalize_modality as _normalize_modality,
    normalize_modality_filter as _normalize_modality_filter,
)
from services.professional_gender import (
    doctor_professional_gender,
    normalize_gender_text,
    normalize_professional_gender,
)
from services.triage_rules import (
    URGENT_RESPONSE,
    detect_urgent_signals,
    suggest_registered_specialties,
)


def _normalize_match_text(value):
    normalized = unicodedata.normalize("NFKD", str(value or "").casefold())
    return "".join(
        character
        for character in normalized
        if not unicodedata.combining(character)
    ).strip()


class MatchmakingService:
    # Pesos ajustáveis de matchmaking (pontos; normalizados por peso ativo).
    # Padrão sugerido: especialidade 35, modalidade 25, localização 20,
    # disponibilidade 10, preferências 10. Critérios sem dados são excluídos
    # e os pesos restantes renormalizados. Filtros obrigatórios (especialidade
    # exigida, modalidade exigida, clínica, região...) são aplicados ANTES da
    # pontuação, então um profissional incompatível nunca ultrapassa outro.
    MATCH_WEIGHTS = {
        "especialidade": 35,
        "modalidade": 25,
        "localizacao": 20,
        "disponibilidade": 10,
        "preferencias": 10,
        "necessidade": 10,
        "perfil_profissional": 5,
        "proximidade": 10,
        "preferencia_genero": 5,
    }

    def __init__(self, repository: DataRepository, appointments: AppointmentService, weights=None):
        self.repository = repository
        self.appointments = appointments
        self.weights = dict(self.MATCH_WEIGHTS)
        if weights:
            self.weights.update(weights)

    def build_response(
        self,
        patient_id,
        need="",
        symptoms=None,
        date=None,
        hour=None,
        actor=None,
        triage_id=None,
        specialty=None,
        doctor_name=None,
        clinic=None,
        clinic_id=None,
        location=None,
        modality=None,
        period=None,
        neighborhood=None,
        latitude=None,
        longitude=None,
        radius_km=None,
        city=None,
        price_min=None,
        price_max=None,
        insurance=None,
        gender_preference=None,
        gender_mandatory=False,
        page=1,
        page_size=20,
        sort_by="relevance",
        mode=None,
    ):
        if triage_id == "":
            triage_id = None
        if clinic_id == "":
            clinic_id = None
        if mode not in (None, "pre_triagem", "busca_tradicional"):
            raise ServiceError("Modo de busca inválido", 400)
        if mode == "pre_triagem" and triage_id is None:
            raise ServiceError("Informe uma pré-triagem concluída", 400)
        if mode == "busca_tradicional" and triage_id is not None:
            raise ServiceError(
                "A busca tradicional não pode usar uma pré-triagem ao mesmo tempo",
                400,
            )
        if specialty is not None and (
            isinstance(specialty, bool) or not isinstance(specialty, (str, int))
        ):
            raise ServiceError("A especialidade selecionada é inválida", 400)
        if specialty is not None:
            specialty = str(specialty).strip()
        for name, value in (
            ("médico", doctor_name),
            ("clínica", clinic),
            ("localização", location),
            ("modalidade", modality),
        ):
            if value is not None and not isinstance(value, str):
                raise ServiceError(f"O filtro de {name} é inválido", 400)
        if clinic_id is not None and (
            isinstance(clinic_id, bool) or not isinstance(clinic_id, (str, int))
        ):
            raise ServiceError("O filtro de clínica é inválido", 400)
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            raise ServiceError("A página solicitada é inválida", 400)
        if (
            not isinstance(page_size, int)
            or isinstance(page_size, bool)
            or not 1 <= page_size <= 50
        ):
            raise ServiceError("A quantidade de resultados por página é inválida", 400)
        if sort_by not in ("relevance", "nome", "name", "melhor_compatibilidade", "price_asc", "price_desc", "menor_preco", "maior_preco", "preco_asc", "preco_desc", "avaliacao", "disponibilidade", "next_available", "rating"):
            raise ServiceError("A ordenação solicitada é inválida", 400)
        if period not in (None, "", "manha", "tarde", "noite", "sem_preferencia"):
            raise ServiceError("O período solicitado é inválido", 400)
        for name, value in (
            ("bairro", neighborhood),
            ("preferência de gênero", gender_preference),
        ):
            if value is not None and not isinstance(value, str):
                raise ServiceError(f"O filtro de {name} é inválido", 400)
        if not isinstance(gender_mandatory, bool):
            raise ServiceError("A modalidade da preferência de gênero é inválida", 400)
        if latitude is not None or longitude is not None:
            try:
                latitude = float(latitude)
                longitude = float(longitude)
            except (TypeError, ValueError):
                raise ServiceError("Coordenadas de localização inválidas", 400)
            if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
                raise ServiceError("Coordenadas de localização inválidas", 400)
        for _pname, _pval in (("price_min", price_min), ("price_max", price_max)):
            if _pval is not None:
                try:
                    _pf = float(_pval)
                except (TypeError, ValueError):
                    raise ServiceError(f"Faixa de preço inválida ({_pname})", 400)
                if _pname == "price_min":
                    price_min = _pf
                else:
                    price_max = _pf
        if price_min is not None and price_max is not None and price_min > price_max:
            raise ServiceError("price_min não pode ser maior que price_max", 400)
        if insurance is not None and not isinstance(insurance, str):
            raise ServiceError("Convênio inválido", 400)
        if city is not None and not isinstance(city, str):
            raise ServiceError("Cidade inválida", 400)
        if radius_km is not None:
            try:
                radius_km = float(radius_km)
            except (TypeError, ValueError):
                raise ServiceError("O raio de proximidade é inválido", 400)
            if not 1 <= radius_km <= 500:
                raise ServiceError("O raio de proximidade deve ficar entre 1 e 500 km", 400)
        if (date is None) != (hour is None) and hour is not None:
            raise ServiceError(
                "Informe a data junto com o horário para filtrar por um horário específico",
                400,
            )
        if date is not None and not isinstance(date, str):
            raise ServiceError("Data inválida", 400)
        if hour is not None and not isinstance(hour, str):
            raise ServiceError("Horário inválido", 400)

        triage = self._load_triage(triage_id, patient_id, actor) if triage_id else None
        if triage is not None:
            triage_data = triage.get("dados") or {}
            preferences = triage.get("preferencias") or {}
            if date is None:
                date = preferences.get("data_desejada")
            if modality is None:
                modality = preferences.get("modalidade")
            if period is None:
                period = preferences.get("periodo")
            if neighborhood is None:
                neighborhood = preferences.get("bairro")
            if gender_preference is None:
                gender_preference = preferences.get("genero_profissional")
            if gender_preference == "sem_preferencia":
                gender_preference = None
            if latitude is None:
                latitude = preferences.get("latitude")
            if longitude is None:
                longitude = preferences.get("longitude")
            if radius_km is None:
                radius_km = preferences.get("raio_km")
            if not gender_mandatory:
                gender_mandatory = bool(
                    preferences.get("genero_obrigatorio", False)
                )
            if triage_data.get("verificacao_seguranca") != "sem_sinal_grave_relatado":
                raise ServiceError(
                    "A checagem de segurança da pré-triagem precisa ser esclarecida antes da busca. "
                    + URGENT_RESPONSE,
                    409,
                )
            need = triage_data.get("queixa_principal") or ""
            symptoms = triage_data.get("sintomas_associados", [])
            urgent_alerts = detect_urgent_signals(
                " ".join(
                    item for item in [need, *symptoms]
                    if isinstance(item, str)
                )
            )
            if urgent_alerts:
                raise ServiceError(URGENT_RESPONSE, 409)
        else:
            if mode == "pre_triagem":
                raise ServiceError("Pré-triagem não encontrada", 404)
            if need or symptoms:
                reported_text = " ".join(
                    [need] + [item for item in (symptoms or []) if isinstance(item, str)]
                )
                if detect_urgent_signals(reported_text):
                    raise ServiceError(URGENT_RESPONSE, 409)
                raise ServiceError(
                    "A busca tradicional aceita profissional, especialidade, clínica ou localização. Para relatar sintomas, inicie a pré-triagem.",
                    400,
                )
        if gender_preference is not None:
            if not isinstance(gender_preference, str):
                raise ServiceError("A preferência de gênero é inválida", 400)
            normalized_preference = normalize_gender_text(gender_preference)
            if normalized_preference in ("sem_preferencia", "sem preferencia"):
                gender_preference = None
            else:
                gender_preference = normalize_professional_gender(
                    gender_preference
                )
                if gender_preference is None:
                    raise ServiceError("A preferência de gênero é inválida", 400)
        # Modalidade canônica: PRESENCIAL / ONLINE / nenhuma (todas).
        if modality is not None and str(modality).strip():
            modality = _normalize_modality_filter(modality)
        else:
            modality = None

        patient = self._get_patient(patient_id, triage, actor)
        catalog = self._active_specialty_catalog()
        specialties_by_name = {
            _normalize_match_text(self._specialty_name(item)): item
            for item in catalog
            if self._specialty_name(item)
        }
        # O catálogo é deduplicado por nome para a busca textual, mas dois
        # registros ativos podem compartilhar o mesmo nome (por exemplo, um
        # legado e um importado). Todos os IDs ativos precisam continuar
        # válidos para quem seleciona a especialidade diretamente pelo ID.
        specialties_by_id = {
            str(item.get("id")): item
            for item in self.repository.get_all("especialidades")
            if item.get("id") is not None
            and normalize_text(item.get("status", "ativo")) == "ativo"
        }
        clinics = [
            item for item in self.repository.get_all("clinicas")
            if normalize_text(item.get("status", "ativo")) == "ativo"
        ]
        clinics_by_id = {
            str(as_id(item.get("id"))): item
            for item in clinics
            if item.get("id") is not None
        }
        clinics_by_name = {}
        ambiguous_clinic_names = set()
        for item in clinics:
            name = item.get("nome") or item.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            key = _normalize_match_text(name)
            if key in clinics_by_name:
                ambiguous_clinic_names.add(key)
            else:
                clinics_by_name[key] = item
        for key in ambiguous_clinic_names:
            clinics_by_name.pop(key, None)
        selected_clinic = None
        if clinic_id is not None:
            selected_clinic = clinics_by_id.get(str(as_id(clinic_id)))
            if selected_clinic is None:
                raise ServiceError(
                    "A clínica selecionada não está cadastrada ou ativa", 404
                )

        if gender_preference is not None and isinstance(
            self.repository, GenderFilteredRepository
        ):
            doctor_records = self.repository.find_doctors_by_gender(
                gender_preference
            )
        else:
            doctor_records = self.repository.get_all("medicos")
        active_doctors = []
        for doctor in deduplicate_demo_doctors(doctor_records):
            if (
                normalize_text(doctor.get("status")) != "ativo"
                or not str(doctor.get("nome", "")).strip()
                or doctor.get("id") is None
                or is_hidden_professional(doctor)
            ):
                continue
            resolved = self._doctor_specialties(
                doctor, specialties_by_name, specialties_by_id
            )
            if not resolved:
                continue
            doctor["_especialidadesCatalogo"] = resolved
            doctor["_clinicasCatalogo"] = self._doctor_clinics(
                doctor, clinics_by_id, clinics_by_name
            )
            active_doctors.append(doctor)

        appointment_records = (
            self.repository.get_all("agendamentos") if date is not None else None
        )
        triage_result = None
        specialty_candidates = []
        if triage is not None:
            suggestions = suggest_registered_specialties(
                triage.get("dados", {}).get("categorias", ["geral"]),
                catalog,
                active_doctors,
            )
            all_suggestions = suggestions["sugeridas_preliminarmente"]
            if specialty:
                selected = None
                specialty_record = specialties_by_id.get(str(specialty).strip())
                if specialty_record is not None:
                    selected = self._specialty_name(specialty_record)
                else:
                    selected_key = _normalize_match_text(specialty)
                    selected = next(
                        (
                            name
                            for name in all_suggestions
                            if _normalize_match_text(name) == selected_key
                        ),
                        None,
                    )
                if selected is not None:
                    selected = next(
                        (
                            name
                            for name in all_suggestions
                            if _normalize_match_text(name)
                            == _normalize_match_text(selected)
                        ),
                        None,
                    )
                if selected is None:
                    raise ServiceError(
                        "Selecione uma especialidade sugerida e cadastrada para esta pré-triagem",
                        400,
                    )
                specialty_candidates = [selected]
            triage_result = {
                "id": triage.get("id"),
                "realizada": True,
                "estado": triage.get("estado"),
                "sintomas": [
                    item for item in [need, *(symptoms or [])]
                    if isinstance(item, str) and item.strip()
                ],
                "especialidades_sugeridas": all_suggestions,
                "especialidades_sugeridas_com_id": suggestions.get(
                    "sugeridas_com_id", []
                ),
                "justificativas": suggestions.get("justificativas", []),
                "regra_recomendacao": suggestions.get("regra"),
                "estado_validacao_clinica": suggestions.get(
                    "estado_validacao_clinica"
                ),
                "fontes_oficiais_consultadas_em": suggestions.get(
                    "fontes_oficiais_consultadas_em"
                ),
                "mensagem": (
                    "As opções são preliminares e foram validadas no catálogo de especialidades."
                    if all_suggestions
                    else "Com as informações confirmadas, não encontrei uma especialidade relacionada no catálogo. Você pode usar a busca tradicional."
                ),
            }
            triage["especialidades_sugeridas"] = suggestions
            # A triagem apresenta possibilidades primeiro. A busca de médicos
            # só ocorre depois que o paciente seleciona uma delas.
            if not specialty:
                self._persist_triage_search(triage, None, [])
                return {
                    "modo": "pre_triagem",
                    "paciente": {"id": patient.get("id"), "nome": patient.get("nome")},
                    "necessidade": need,
                    "triagem": triage_result,
                    "recomendacoes": [],
                    "paginacao": {
                        "pagina": 1,
                        "por_pagina": page_size,
                        "total": 0,
                        "total_paginas": 0,
                        "ordenacao": sort_by,
                    },
                }
        else:
            selected_name = None
            if specialty and specialty.strip():
                selected_name = self._validated_specialty_name(
                    specialty, specialties_by_name, specialties_by_id
                )
                specialty = selected_name
                specialty_candidates = [selected_name]

        specialty_rank = {
            _normalize_match_text(name): rank
            for rank, name in enumerate(specialty_candidates)
        }
        query = "" if triage is not None else str(need or "").strip()
        doctors = []
        for doctor in active_doctors:
            doctor_specialties = doctor["_especialidadesCatalogo"]
            matching_specialty = next(
                (name for name in specialty_candidates
                 if any(_normalize_match_text(value) == _normalize_match_text(name)
                        for value in doctor_specialties)),
                None,
            )
            if triage is not None and matching_specialty is None:
                continue
            if triage is None and specialty_candidates and matching_specialty is None:
                continue

            doctor_clinics = doctor["_clinicasCatalogo"]
            profile_values = self._profile_values(doctor, doctor_clinics, doctor_specialties)
            doctor_modalities = self._doctor_modalities(doctor)
            doctor_gender = self._doctor_gender(doctor)
            if gender_preference and doctor_gender != gender_preference:
                continue
            if doctor_name and not self._contains_filter(
                doctor_name, [doctor.get("nome", "")]
            ):
                continue
            if clinic and not self._contains_filter(
                clinic, [item.get("nome", "") for item in doctor_clinics]
            ):
                continue
            if selected_clinic and not any(
                str(item.get("id")) == str(selected_clinic.get("id"))
                for item in doctor_clinics
            ):
                continue
            if location and not self._contains_filter(
                location, self._locations(doctor, doctor_clinics)
            ):
                continue
            if modality and modality not in doctor_modalities:
                continue
            if neighborhood and not self._contains_filter(
                neighborhood,
                self._locations(doctor, doctor_clinics),
            ):
                continue
            if city and not self._contains_filter(
                city, self._locations(doctor, doctor_clinics)
            ):
                continue
            doctor_price = self._doctor_price(doctor)
            if price_min is not None and (doctor_price is None or doctor_price < price_min):
                continue
            if price_max is not None and (doctor_price is None or doctor_price > price_max):
                continue
            if insurance and not self._contains_filter(
                insurance, self._insurances(doctor)
            ):
                continue
            distance_km = self._distance_km(
                latitude,
                longitude,
                doctor,
                doctor_clinics,
            )
            if radius_km is not None:
                if distance_km is None or distance_km > radius_km:
                    continue
            if query and not self._contains_filter(query, profile_values):
                continue

            availability_checked = date is not None
            available = None
            matching_slots = []
            availability_verified = False
            if availability_checked:
                # Consulta a agenda completa do dia e aplica o horário como
                # filtro local. Pedir ``hours=[hour]`` faria get_availability
                # levantar 400 para qualquer profissional sem esse horário,
                # abortando a busca inteira em vez de apenas descartá-lo.
                availability = self.appointments.get_availability(
                    doctor.get("id"),
                    date,
                    None,
                    modality=modality,
                    doctor_record=doctor,
                    appointment_records=appointment_records,
                    clinics_by_id=clinics_by_id,
                )
                availability_verified = bool(availability.get("verificada"))
                matching_slots = [
                    slot for slot in availability.get("horarios", [])
                    if slot.get("disponivel")
                ]
                if hour is not None:
                    matching_slots = [
                        slot for slot in matching_slots
                        if slot.get("hora") == hour
                    ]
                if period and period not in ("", "sem_preferencia"):
                    matching_slots = [
                        slot for slot in matching_slots
                        if self._slot_matches_period(slot.get("hora"), period)
                    ]
                available = bool(matching_slots) if hour is None else bool(matching_slots)
                if hour is not None and not available:
                    continue

            if triage is not None:
                justification = next(
                    (
                        item.get("justificativa")
                        for item in triage_result.get("justificativas", [])
                        if _normalize_match_text(item.get("especialidade"))
                        == _normalize_match_text(matching_specialty)
                    ),
                    "Atua na especialidade relacionada ao relato confirmado na pré-triagem.",
                )
                reason_type = "pre_triagem"
            elif matching_specialty:
                justification = (
                    f"Este profissional está cadastrado em {matching_specialty}, "
                    "a especialidade selecionada na busca."
                )
                reason_type = "especialidade"
            elif doctor_name:
                justification = "O nome deste profissional corresponde ao filtro informado."
                reason_type = "medico"
            elif clinic:
                justification = "Este profissional atende na clínica localizada pelo filtro informado."
                reason_type = "clinica"
            elif location:
                justification = "Este profissional atende na localização informada."
                reason_type = "localizacao"
            else:
                justification = "Os dados cadastrados do profissional correspondem à sua busca."
                reason_type = "busca_textual"

            compatibility = self._compatibility(
                doctor,
                doctor_specialties,
                doctor_clinics,
                doctor_modalities,
                matching_specialty,
                triage_result,
                modality,
                location,
                clinic_id,
                selected_clinic,
                period,
                date,
                available,
                availability_verified,
                latitude,
                longitude,
                distance_km,
                doctor_gender,
                gender_preference,
                gender_mandatory,
            )
            item = {
                "id": doctor.get("id"),
                "nome": doctor.get("nome"),
                "especialidade": matching_specialty or doctor_specialties[0],
                "especialidades": doctor_specialties,
                "crm": self._validated_crm(doctor),
                "correspondencia": {
                    "especialidade": matching_specialty,
                    "tipo": "exata" if matching_specialty else reason_type,
                    "justificativa": justification,
                },
                "justificativa": justification,
                "clinicas": doctor_clinics,
                "disponibilidade": {
                    "verificada": availability_verified,
                    "data": date,
                    "hora": hour,
                    "disponivel": available,
                },
                "disponivel": available,
                "prioridade": "especialidade_e_disponibilidade"
                if availability_checked else "cadastro_compativel",
                "compatibilidade": compatibility,
                "secao_recomendacao": (
                    "melhor_compatibilidade"
                    if compatibility["dados_suficientes"]
                    and compatibility["pontuacao"] >= 75
                    and not (
                        date is not None
                        and availability_verified is False
                    )
                    else "outras_opcoes"
                ),
            }
            if distance_km is not None:
                item["distanciaKm"] = round(distance_km, 1)
                item["distanciaTipo"] = "linha_reta"
            item.update(self._public_profile(doctor))
            if matching_slots:
                item["horariosDisponiveis"] = matching_slots
            doctors.append(item)

        if sort_by in ("nome", "name"):
            doctors.sort(
                key=lambda item: (
                    _normalize_match_text(item["nome"]),
                    str(item["id"]),
                )
            )
        elif sort_by in ("price_asc", "menor_preco", "preco_asc"):
            doctors.sort(key=lambda item: (
                self._item_price(item) if self._item_price(item) is not None else float("inf"),
                _normalize_match_text(item["nome"]), str(item["id"])))
        elif sort_by in ("price_desc", "maior_preco", "preco_desc"):
            doctors.sort(key=lambda item: (
                -(self._item_price(item) if self._item_price(item) is not None else float("-inf")),
                _normalize_match_text(item["nome"]), str(item["id"])))
        elif sort_by in ("avaliacao", "rating"):
            doctors.sort(key=lambda item: (
                -self._item_rating(item),
                _normalize_match_text(item["nome"]), str(item["id"])))
        elif sort_by in ("disponibilidade", "next_available"):
            doctors.sort(key=lambda item: (
                0 if item.get("disponivel") else 1,
                -item["compatibilidade"]["pontuacao"],
                _normalize_match_text(item["nome"]), str(item["id"])))
        elif sort_by == "relevance":
            doctors.sort(
                key=lambda item: (
                    -item["compatibilidade"]["pontuacao"],
                    item.get("distanciaKm")
                    if item.get("distanciaKm") is not None
                    else float("inf"),
                    specialty_rank.get(_normalize_match_text(item["especialidade"]), 999),
                    _normalize_match_text(item["nome"]),
                    str(item["id"]),
                )
            )
        total_results = len(doctors)
        total_pages = (total_results + page_size - 1) // page_size
        current_page = min(page, max(total_pages, 1))
        start = (current_page - 1) * page_size
        recommendations = doctors[start : start + page_size]
        if triage is not None:
            self._persist_triage_search(triage, specialty, recommendations)
        else:
            triage_result = {
                "id": None,
                "realizada": False,
                "estado": "nao_realizada",
                "sintomas": [],
                "especialidades_sugeridas": [],
                "justificativas": [],
                "mensagem": "Busca tradicional: os resultados correspondem aos filtros informados, sem análise de sintomas ou recomendação da IA.",
            }
        return {
            "modo": "pre_triagem" if triage is not None else "busca_tradicional",
            "paciente": {"id": patient.get("id"), "nome": patient.get("nome")},
            "necessidade": need or specialty or doctor_name or clinic or location or "",
            "triagem": triage_result,
            "filtros": {
                "especialidade": specialty,
                "medico": doctor_name,
                "clinica": clinic
                or (
                    (selected_clinic.get("nome") or selected_clinic.get("name"))
                    if selected_clinic
                    else None
                ),
                "clinica_id": selected_clinic.get("id")
                if selected_clinic
                else None,
                "localizacao": location,
                "modalidade": modality,
                "texto": query,
            },
            "recomendacoes": recommendations,
            "paginacao": {
                "pagina": current_page,
                "por_pagina": page_size,
                "total": total_results,
                "total_paginas": total_pages,
                "ordenacao": sort_by,
            },
        }

    def _load_triage(self, triage_id, patient_id, actor):
        triage = self.repository.get_by_id("triagens", triage_id)
        if triage is None:
            raise ServiceError("Pré-triagem não encontrada", 404)
        if triage.get("estado") == "urgent_referral":
            raise ServiceError(
                "A pré-triagem indicou possível urgência. " + URGENT_RESPONSE,
                409,
            )
        if triage.get("estado") != "pending_matchmaking":
            raise ServiceError(
                "Conclua e confirme a pré-triagem antes de buscar profissionais",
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
        return triage

    def _get_patient(self, patient_id, triage, actor):
        if triage is not None:
            patient_id = triage.get("pacienteId")
        patient_id = as_id(patient_id)
        patient = next(
            (
                item for item in self.repository.get_all("pacientes")
                if as_id(item.get("id")) == patient_id
            ),
            None,
        )
        if patient is None:
            raise ServiceError("Paciente não encontrado", 404)
        if actor and not is_admin(actor):
            if user_role(actor) != "paciente" or not owns_profile(patient, actor):
                raise ServiceError("Acesso não autorizado", 403)
        return patient

    def _active_specialty_catalog(self):
        result = []
        seen = set()
        for item in self.repository.get_all("especialidades"):
            if normalize_text(item.get("status", "ativo")) != "ativo":
                continue
            name = self._specialty_name(item)
            key = _normalize_match_text(name)
            if not key or key in seen:
                continue
            seen.add(key)
            result.append(item)
        return result

    @staticmethod
    def _specialty_name(item):
        value = item.get("nome") or item.get("name") or item.get("especialidade")
        return value.strip() if isinstance(value, str) else ""

    @staticmethod
    def _validated_specialty_name(value, by_name, by_id):
        name = str(value).strip()
        record = by_id.get(name) or by_name.get(_normalize_match_text(name))
        if record is None:
            raise ServiceError(
                "Essa especialidade não está cadastrada no catálogo ativo", 404
            )
        return MatchmakingService._specialty_name(record)

    def _doctor_specialties(self, doctor, by_name, by_id):
        references = []
        for field in ("especialidade", "especialidades", "especialidadeIds", "specialties"):
            value = doctor.get(field)
            if isinstance(value, list):
                references.extend(value)
            elif value:
                references.append(value)
        names = []
        seen = set()
        for reference in references:
            if isinstance(reference, dict):
                identifier = reference.get("id") or reference.get("_id")
                label = (
                    reference.get("nome")
                    or reference.get("name")
                    or reference.get("especialidade")
                )
            else:
                identifier = reference if str(reference) in by_id else None
                label = reference if isinstance(reference, str) and identifier is None else None
            record = by_id.get(str(identifier)) if identifier is not None else None
            if record is None and label:
                record = by_name.get(_normalize_match_text(label))
            if record is None:
                continue
            name = self._specialty_name(record)
            key = _normalize_match_text(name)
            if name and key not in seen:
                seen.add(key)
                names.append(name)
        return names

    def _doctor_clinics(self, doctor, clinics_by_id, clinics_by_name):
        references = []
        for field in ("clinicaId", "clinicId", "clinicaIds", "clinicasIds"):
            value = doctor.get(field)
            if isinstance(value, list):
                references.extend(value)
            elif value is not None:
                references.append(value)
        raw_clinics = doctor.get("clinicas")
        if isinstance(raw_clinics, list):
            references.extend(raw_clinics)
        result = []
        seen = set()
        for reference in references:
            if isinstance(reference, dict):
                identifier = reference.get("id") or reference.get("_id")
                name = reference.get("nome") or reference.get("name")
                record = clinics_by_id.get(str(as_id(identifier))) if identifier is not None else None
                candidate = record
                if candidate is None and identifier is None and isinstance(name, str):
                    candidate = clinics_by_name.get(_normalize_match_text(name))
            else:
                candidate = clinics_by_id.get(str(as_id(reference)))
                if candidate is None and isinstance(reference, str):
                    candidate = clinics_by_name.get(_normalize_match_text(reference))
            if candidate is None:
                continue
            name = candidate.get("nome") or candidate.get("name") or candidate.get("clinicaNome")
            if not isinstance(name, str) or not name.strip():
                continue
            identifier = candidate.get("id")
            key = str(identifier if identifier is not None else _normalize_match_text(name))
            if key in seen:
                continue
            seen.add(key)
            result.append(
                {
                    "id": identifier,
                    "nome": name.strip(),
                    "localizacao": candidate.get("localizacao") or candidate.get("endereco") or candidate.get("cidade"),
                    "cidade": candidate.get("cidade"),
                    "bairro": candidate.get("bairro"),
                    "latitude": candidate.get("latitude"),
                    "longitude": candidate.get("longitude"),
                }
            )
        return result

    @staticmethod
    def _locations(doctor, clinics):
        values = [
            doctor.get("localizacao"),
            doctor.get("endereco"),
            doctor.get("cidade"),
            doctor.get("bairro"),
        ]
        for item in clinics:
            values.extend(
                (
                    item.get("localizacao"),
                    item.get("cidade"),
                    item.get("bairro"),
                    item.get("endereco"),
                )
            )
        return [value for value in values if isinstance(value, str)]

    def _profile_values(self, doctor, clinics, specialties):
        return [
            doctor.get("nome", ""),
            *specialties,
            doctor.get("descricao", ""),
            doctor.get("biografia", ""),
            *[item.get("nome", "") for item in clinics],
            *[item.get("descricao", "") for item in clinics],
            *self._locations(doctor, clinics),
        ]

    @staticmethod
    def _doctor_modalities(doctor):
        # Modalidades canônicas (PRESENCIAL/ONLINE); lê `modalidades` + legado `modalidade`.
        return _canonical_doctor_modalities(doctor)


    @staticmethod
    def _doctor_price(doctor):
        for field in ("valorConsulta", "precoConsulta", "preco", "valor"):
            value = doctor.get(field)
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                cleaned = value.strip().replace("R$", "").replace(".", "").replace(",", ".").strip()
                try:
                    return float(cleaned)
                except ValueError:
                    continue
        return None

    @staticmethod
    def _item_price(item):
        value = item.get("valorConsulta")
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return float(value)
        return None

    @staticmethod
    def _item_rating(item):
        value = item.get("avaliacaoDemonstrativa")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        rating = item.get("avaliacao")
        if isinstance(rating, dict):
            nota = rating.get("nota")
            if isinstance(nota, (int, float)) and not isinstance(nota, bool):
                return float(nota)
        return 0.0

    @staticmethod
    def _insurances(doctor):
        raw = doctor.get("convenios") or doctor.get("convenio") or doctor.get("insurances") or []
        if isinstance(raw, str):
            return [raw]
        return [v for v in raw if isinstance(v, str)]

    @staticmethod
    def _doctor_gender(doctor):
        return doctor_professional_gender(doctor)

    @staticmethod
    def _haversine_km(latitude_a, longitude_a, latitude_b, longitude_b):
        latitude_a = radians(float(latitude_a))
        longitude_a = radians(float(longitude_a))
        latitude_b = radians(float(latitude_b))
        longitude_b = radians(float(longitude_b))
        latitude_delta = latitude_b - latitude_a
        longitude_delta = longitude_b - longitude_a
        haversine = (
            sin(latitude_delta / 2) ** 2
            + cos(latitude_a)
            * cos(latitude_b)
            * sin(longitude_delta / 2) ** 2
        )
        return 6371.0 * 2 * asin(sqrt(haversine))

    def _distance_km(self, latitude, longitude, doctor, doctor_clinics):
        if latitude is None or longitude is None:
            return None
        try:
            patient_latitude = float(latitude)
            patient_longitude = float(longitude)
        except (TypeError, ValueError):
            return None

        locations = []
        for clinic in doctor_clinics:
            if clinic.get("latitude") is not None and clinic.get("longitude") is not None:
                locations.append((clinic["latitude"], clinic["longitude"]))
        for field_latitude, field_longitude in (
            ("latitude", "longitude"),
            ("lat", "lng"),
        ):
            if (
                doctor.get(field_latitude) is not None
                and doctor.get(field_longitude) is not None
            ):
                locations.append(
                    (doctor[field_latitude], doctor[field_longitude])
                )
        distances = []
        for latitude_value, longitude_value in locations:
            try:
                distances.append(
                    self._haversine_km(
                        patient_latitude,
                        patient_longitude,
                        latitude_value,
                        longitude_value,
                    )
                )
            except (TypeError, ValueError):
                continue
        return min(distances) if distances else None

    @staticmethod
    def _contains_filter(query, values):
        needle = _normalize_match_text(query)
        if not needle:
            return True
        searchable = " ".join(
            _normalize_match_text(value)
            for value in values
            if isinstance(value, str)
        )
        return all(token in searchable for token in needle.split())

    @staticmethod
    def _validated_crm(doctor):
        if doctor.get("crmValidado") is True or normalize_text(doctor.get("validacaoCrm")) == "validado":
            value = doctor.get("crm")
            return value if isinstance(value, str) and value.strip() else None
        return None

    @staticmethod
    def _public_profile(doctor):
        allowed = (
            "fotoUrl", "foto", "avatar",
            "localizacao", "cidade", "endereco", "modalidade", "descricao",
            "biografia", "formacao", "experiencia",
            "bairro", "genero", "generoProfissional",
            "especialidadesAdicionais", "valorConsulta", "precoConsulta",
            "preco", "valor", "convenios", "idiomas", "servicos",
        )
        profile = {
            field: doctor[field]
            for field in allowed
            if field in doctor
            and isinstance(doctor[field], (str, list))
            and doctor[field] not in ("", [])
            and (
                isinstance(doctor[field], str)
                or all(isinstance(item, str) for item in doctor[field])
            )
        }
        # Modalidades canônicas + transparência de dados fictícios.
        profile["modalidades"] = _canonical_doctor_modalities(doctor)
        profile["modalidade"] = profile["modalidades"]
        demo = is_demo_professional(doctor)
        profile["isDemo"] = demo
        profile["is_demo"] = demo
        profile["perfilDemonstrativo"] = demo
        profile["verificado"] = bool(
            (doctor.get("crmValidado") is True
             or normalize_text(doctor.get("validacaoCrm")) == "validado")
            and not demo
        )
        if doctor.get("origem"):
            profile["origem"] = str(doctor.get("origem"))
        # Valor demonstrativo / convênios quando cadastrados (nunca inventados).
        for price_field in ("valorConsulta", "precoConsulta", "preco", "valor"):
            value = doctor.get(price_field)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                profile.setdefault("valorConsulta", value)
                break
        return profile

    @staticmethod
    def _slot_matches_period(hour, period):
        if not isinstance(hour, str) or ":" not in hour:
            return False
        try:
            minute = int(hour.split(":", 1)[0]) * 60 + int(hour.split(":", 1)[1])
        except (TypeError, ValueError):
            return False
        if period == "manha":
            return minute < 12 * 60
        if period == "tarde":
            return 12 * 60 <= minute < 18 * 60
        if period == "noite":
            return minute >= 18 * 60
        return True

    def _compatibility(
        self,
        doctor,
        doctor_specialties,
        doctor_clinics,
        doctor_modalities,
        matching_specialty,
        triage_result,
        modality,
        location,
        clinic_id,
        selected_clinic,
        period,
        date,
        available,
        availability_checked,
        latitude,
        longitude,
        distance_km,
        doctor_gender,
        gender_preference,
        gender_mandatory,
    ):
        weights = dict(self.weights)
        scores = {}
        criteria = []
        unverifiable = []

        if matching_specialty:
            scores["especialidade"] = 1.0
            criteria.append(
                f"Atende na especialidade {matching_specialty} relacionada à busca."
            )
        else:
            scores["especialidade"] = 0.0

        if triage_result and triage_result.get("realizada"):
            scores["necessidade"] = 1.0 if matching_specialty else 0.0
            if matching_specialty:
                criteria.append(
                    "A especialidade selecionada corresponde às opções validadas pela pré-triagem."
                )
        else:
            scores.pop("necessidade", None)
            unverifiable.append("necessidade clínica detalhada")

        # Modalidade (peso próprio); filtro obrigatório já aplicado antes.
        if modality:
            matched = _normalize_modality(modality) in doctor_modalities
            scores["modalidade"] = 1.0 if matched else 0.0
            if matched:
                criteria.append(
                    "Oferece atendimento "
                    + ("Online" if _normalize_modality(modality) == ONLINE else "Presencial")
                    + ", conforme sua preferência."
                )
        else:
            scores.pop("modalidade", None)
            unverifiable.append("modalidade de atendimento")

        # Preferências adicionais (ex.: clínica selecionada).
        if selected_clinic:
            matched = any(
                str(item.get("id")) == str(selected_clinic.get("id"))
                for item in doctor_clinics
            )
            scores["preferencias"] = 1.0 if matched else 0.0
            if matched:
                criteria.append(
                    f"Atende na clínica {selected_clinic.get('nome') or selected_clinic.get('name')}, conforme sua preferência."
                )
        else:
            scores.pop("preferencias", None)

        if gender_preference:
            weights["preferencia_genero"] = 10
            if doctor_gender is None:
                scores["preferencia_genero"] = 0.5 if not gender_mandatory else 0.0
                unverifiable.append("gênero profissional declarado")
            elif _normalize_match_text(doctor_gender) == _normalize_match_text(gender_preference):
                scores["preferencia_genero"] = 1.0
                criteria.append(
                    "O profissional declarou correspondência com a preferência de gênero informada."
                )
            else:
                scores["preferencia_genero"] = 0.0

        if distance_km is not None:
            weights["proximidade"] = 20
            scores["proximidade"] = max(0.0, 1.0 - (distance_km / 100.0))
            criteria.append(
                f"Local de atendimento está a aproximadamente {distance_km:.1f} km em linha reta."
            )
        elif latitude is not None or longitude is not None:
            unverifiable.append("distância geográfica")

        if location:
            matched = bool(
                self._contains_filter(location, self._locations(doctor, doctor_clinics))
            )
            scores["localizacao"] = 1.0 if matched else 0.0
            if matched:
                criteria.append("A localização cadastrada corresponde à região informada.")
        else:
            scores.pop("localizacao", None)
            unverifiable.append("localização preferida")

        if availability_checked:
            scores["disponibilidade"] = 1.0 if available else 0.0
            if available:
                criteria.append(
                    "Possui horário real disponível"
                    + (
                        f" no período de {period}."
                        if period and period not in ("", "sem_preferencia")
                        else " na data consultada."
                    )
                )
        else:
            scores.pop("disponibilidade", None)
            unverifiable.append("disponibilidade em data específica")

        professional_matches = []
        if self._validated_crm(doctor):
            professional_matches.append("registro profissional informado")
        if doctor.get("formacao"):
            professional_matches.append("formação cadastrada")
        if doctor.get("experiencia"):
            professional_matches.append("experiência cadastrada")
        if professional_matches:
            scores["perfil_profissional"] = 1.0
            criteria.append(
                "Possui informações profissionais cadastradas: "
                + ", ".join(professional_matches)
                + "."
            )
        else:
            scores.pop("perfil_profissional", None)
            unverifiable.append("informações profissionais verificáveis")

        active_weights = sum(weights[key] for key in scores)
        weighted = sum(weights[key] * scores[key] for key in scores)
        score = round((weighted / active_weights) * 100) if active_weights else 0
        return {
            "pontuacao": score,
            "dados_suficientes": bool(scores),
            "criterios": criteria,
            "criterios_nao_verificados": sorted(set(unverifiable)),
            "pesos_normalizados": {
                key: round((weights[key] / active_weights) * 100)
                if active_weights
                else 0
                for key in scores
            },
            "nota": "Pontuação representa correspondência com os dados cadastrados e preferências informadas, não qualidade clínica ou resultado do atendimento.",
        }

    def _persist_triage_search(self, triage, specialty, recommendations):
        matchmaking = triage.get("matchmaking") or {}
        matchmaking["ultimaBusca"] = {
            "especialidadeSelecionada": specialty or None,
            "profissionaisIds": [item["id"] for item in recommendations],
            "data": None,
            "hora": None,
            "disponibilidadeVerificada": False,
            "criadoEm": datetime.now(timezone.utc).isoformat(),
        }
        triage["matchmaking"] = matchmaking
        triage["atualizadoEm"] = datetime.now(timezone.utc).isoformat()
        self.repository.replace("triagens", triage)
