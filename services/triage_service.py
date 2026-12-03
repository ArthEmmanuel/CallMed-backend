from datetime import datetime, timezone
import re
from uuid import uuid4
from zoneinfo import ZoneInfo

from repositories.data_repository import DataRepository
from services.authorization import is_admin, user_role
from services.ai_provider import AIProviderError
from services.errors import ServiceError
from services.triage_rules import (
    FOLLOW_UP_FIELDS,
    QUESTIONS,
    RULES_VERSION,
    SAFETY_SCREEN_QUESTION,
    SOURCES,
    SOURCES_REVIEWED_ON,
    URGENT_RESPONSE,
    classify_categories,
    classify_reply,
    detect_urgent_signals,
    infer_fields,
    normalize_text,
    normalize_symptom_text,
    suggest_registered_specialties,
)


MAX_MESSAGE_LENGTH = 2000
MAX_CONVERSATION_MESSAGES = 100
MATCHMAKING_PREFERENCE_QUESTIONS = {
    "data_desejada",
    "periodo",
    "modalidade",
    "localizacao_match",
    "genero_profissional_match",
}
UNKNOWN_ANSWERS = {"nao sei", "não sei", "prefiro nao dizer", "prefiro não dizer"}
YES_ANSWERS = {"sim", "s", "yes", "tenho", "estou"}
NO_ANSWERS = {"nao", "não", "n", "nenhum", "nenhuma"}
CORRECTABLE_FIELDS = {
    "queixa_principal",
    "localizacao",
    "circunstancias",
    "duracao",
    "frequencia",
    "intensidade",
    "evolucao",
    "sintomas_associados",
    "impacto",
}


class TriageService:
    def __init__(self, repository: DataRepository, ai_provider=None):
        self.repository = repository
        self.ai_provider = ai_provider

    def create_conversation(self, actor, patient_id=None):
        if not is_admin(actor) and user_role(actor) != "paciente":
            raise ServiceError("Acesso não autorizado", 403)

        patient = self._resolve_patient(actor, patient_id)
        now = self._now()
        requires_external_consent = bool(
            getattr(self.ai_provider, "requires_external_consent", False)
        )
        initial_state = (
            "consent_review" if requires_external_consent else "collecting_symptoms"
        )
        conversation = {
            "id": uuid4().hex,
            "usuarioId": actor.get("id"),
            "pacienteId": patient.get("id"),
            "status": initial_state,
            "estado": initial_state,
            "aguardando": (
                "consentimento_ia" if requires_external_consent else "queixa_principal"
            ),
            "dados": {
                "queixa_principal": None,
                "categorias": [],
                "localizacao": None,
                "circunstancias": None,
                "duracao": None,
                "frequencia": None,
                "intensidade": None,
                "evolucao": None,
                "sintomas_associados": [],
                "impacto": None,
                "sinais_alerta": [],
                "verificacao_seguranca": None,
                "respostas_incertas": [],
                "confirmacao_resumo": False,
            },
            "preferencias": {
                "data_desejada": None,
                "periodo": None,
                "modalidade": None,
                "cidade": None,
                "bairro": None,
                "clinica_id": None,
                "genero_profissional": None,
                "genero_obrigatorio": False,
                "raio_km": None,
                "latitude": None,
                "longitude": None,
                "acessibilidade": None,
                "lingua": None,
                "convenio": None,
                "ampliar_busca": False,
            },
            "regra_triagem": RULES_VERSION,
            "base_conhecimento": {
                "versao_regras": RULES_VERSION,
                "fontes_oficiais_consultadas_em": SOURCES_REVIEWED_ON,
                "validacao_clinica": "pendente_revisao_profissional",
            },
            "motor_interpretacao": {
                "provedor": (
                    "aguardando_consentimento"
                    if requires_external_consent
                    else getattr(self.ai_provider, "name", "regras_locais")
                ),
                "modelo": (
                    None
                    if requires_external_consent
                    else getattr(self.ai_provider, "model", None)
                ),
            },
            "fontes_seguranca": SOURCES,
            "mensagens": [],
            "contexto_conversacional": {
                "ultima_pergunta": None,
                "perguntas_por_campo": {},
                "historico_perguntas": [],
                "respostas_incertas": [],
            },
            "criadoEm": now,
            "atualizadoEm": now,
        }
        self._append_message(
            conversation,
            "assistant",
            "Oi! Vou ajudar a organizar o que você está sentindo. Isso não é "
            "um diagnóstico e não substitui avaliação profissional.",
        )
        if requires_external_consent:
            conversation["consentimento_provedor_externo"] = {
                "status": "pendente",
                "provedor": getattr(self.ai_provider, "name", "externo"),
                "solicitadoEm": now,
            }
            provider_label = getattr(self.ai_provider, "name", "provedor externo").title()
            self._ask(
                conversation,
                "consentimento_ia",
                f"Para usar a interpretação semântica, o CallMed enviará à {provider_label} "
                "a mensagem atual, um trecho curto do histórico e alguns campos "
                "estruturados do relato já coletados. "
                "O sistema não acrescenta seu nome ou ID cadastrado e tenta remover "
                "CPF, telefone e e-mail detectáveis, mas o texto que você escrever "
                "ainda pode conter informações que identifiquem você. A conversa "
                "também fica salva no CallMed. Na OpenAI, store=false reduz o "
                "armazenamento do estado da resposta, mas os logs de segurança "
                "podem ter retenção de até 30 dias conforme a configuração da conta. "
                "Você pode recusar e seguir somente com regras locais. Isso não é "
                "atendimento médico. Autoriza esse envio? Responda sim ou não.",
                state="consent_review",
            )
        else:
            self._ask(
                conversation,
                "queixa_principal",
                "O que você está sentindo ou qual é a sua principal preocupação?",
            )
        self.repository.insert("triagens", conversation)
        return conversation

    def list_conversations(self, actor):
        conversations = self.repository.get_all("triagens")
        if is_admin(actor):
            return sorted(
                conversations,
                key=lambda item: item.get("criadoEm", ""),
                reverse=True,
            )
        return sorted(
            (
                item
                for item in conversations
                if str(item.get("usuarioId")) == str(actor.get("id"))
            ),
            key=lambda item: item.get("criadoEm", ""),
            reverse=True,
        )

    def get_conversation(self, conversation_id, actor):
        conversation = self._get_owned_conversation(conversation_id, actor)
        return conversation

    def delete_conversation(self, conversation_id, actor):
        conversation = self._get_owned_conversation(conversation_id, actor)
        self.repository.delete("triagens", conversation["id"])
        return {"mensagem": "Conversa de triagem excluída"}

    def correct_conversation(self, conversation_id, payload, actor):
        if not isinstance(payload, dict) or not isinstance(
            payload.get("correcoes"), dict
        ):
            raise ServiceError(
                "Informe os campos corrigidos no objeto 'correcoes'", 400
            )
        corrections = payload["correcoes"]
        if not corrections:
            raise ServiceError("Informe ao menos uma correção", 400)
        invalid_fields = set(corrections) - CORRECTABLE_FIELDS
        if invalid_fields:
            raise ServiceError(
                "Campo não permitido para correção: "
                + ", ".join(sorted(invalid_fields)),
                400,
            )

        conversation = self._get_owned_conversation(conversation_id, actor)
        if conversation.get("estado") == "urgent_referral":
            raise ServiceError(
                "A orientação urgente não pode ser removida pela triagem",
                409,
            )
        data = conversation["dados"]
        if "queixa_principal" in corrections:
            for field in (
                "localizacao",
                "circunstancias",
                "duracao",
                "frequencia",
                "intensidade",
                "evolucao",
                "sintomas_associados",
                "impacto",
            ):
                data[field] = [] if field == "sintomas_associados" else None
            data.pop("campos_nao_informados", None)
            data.pop("relatou_sem_sintomas_associados", None)
        for field, value in corrections.items():
            if field == "queixa_principal":
                if not isinstance(value, str) or not value.strip():
                    raise ServiceError("A queixa principal é inválida", 400)
                data[field] = value.strip()[:MAX_MESSAGE_LENGTH]
                data["categorias"] = classify_categories(data[field])
                data.update(
                    {
                        key: inferred
                        for key, inferred in infer_fields(data[field]).items()
                        if not data.get(key)
                    }
                )
            elif field == "sintomas_associados":
                if isinstance(value, str):
                    value = [part.strip() for part in re.split(r"[,;]", value)]
                if (
                    not isinstance(value, list)
                    or any(not isinstance(item, str) for item in value)
                ):
                    raise ServiceError(
                        "sintomas_associados deve ser texto ou lista de textos",
                        400,
                    )
                data[field] = [item.strip()[:200] for item in value if item.strip()]
            elif value is not None and (
                not isinstance(value, str) or not value.strip()
            ):
                raise ServiceError(f"{field} deve ser um texto não vazio", 400)
            else:
                data[field] = value.strip()[:200] if isinstance(value, str) else value

        alerts = detect_urgent_signals(
            " ".join(
                value
                for value in (
                    data.get("queixa_principal", ""),
                    *data.get("sintomas_associados", []),
                )
                if isinstance(value, str)
            )
        )
        if alerts:
            return self._set_urgent_referral(conversation, alerts)

        data["confirmacao_resumo"] = False
        conversation["estado"] = "triage_summary"
        conversation["status"] = "triage_summary"
        conversation["resumo"] = self._build_summary(conversation)
        self._ask(
            conversation,
            "confirmar_resumo",
            conversation["resumo"]
            + "\n\nEste resumo está correto? Responda “sim” para continuar "
            "ou “não” e depois indique o que deseja corrigir.",
        )
        return self._save(conversation)

    def send_message(self, conversation_id, text, actor, client_message_id=None):
        if not isinstance(text, str) or not text.strip():
            raise ServiceError("A mensagem deve ser um texto não vazio", 400)
        text = text.strip()
        if len(text) > MAX_MESSAGE_LENGTH:
            raise ServiceError(
                f"A mensagem deve ter no máximo {MAX_MESSAGE_LENGTH} caracteres",
                400,
            )

        conversation = self._get_owned_conversation(conversation_id, actor)
        if client_message_id is not None:
            if not isinstance(client_message_id, str) or not re.fullmatch(
                r"[A-Za-z0-9_-]{8,100}", client_message_id
            ):
                raise ServiceError("Identificador da mensagem inválido", 400) from None
            previous_message = next(
                (
                    message
                    for message in conversation.get("mensagens", [])
                    if message.get("papel") == "user"
                    and message.get("client_message_id") == client_message_id
                ),
                None,
            )
            if previous_message:
                if previous_message.get("conteudo") != text:
                    raise ServiceError(
                        "O identificador já foi usado por outra mensagem", 409
                    )
                return conversation
            if client_message_id in conversation.get(
                "processed_client_message_ids", []
            ):
                return conversation
        if conversation["estado"] in {
            "urgent_referral",
            "pending_matchmaking",
            "completed",
        }:
            raise ServiceError(
                "Esta conversa não aceita novas mensagens neste estado", 409
            )
        if len(conversation["mensagens"]) >= MAX_CONVERSATION_MESSAGES:
            raise ServiceError(
                "Limite de mensagens da conversa atingido", 409
            )

        self._append_message(conversation, "user", text)
        if client_message_id:
            conversation["mensagens"][-1]["client_message_id"] = client_message_id
            processed_ids = conversation.setdefault(
                "processed_client_message_ids", []
            )
            processed_ids.append(client_message_id)
            del processed_ids[:-200]
        normalized_text = normalize_symptom_text(text)
        conversation["mensagens"][-1]["texto_normalizado"] = normalized_text
        if normalized_text != normalize_text(text):
            conversation["mensagens"][-1]["interpretacao_provavel"] = normalized_text
            conversation["mensagens"][-1]["normalizacao_confirmada_pelo_paciente"] = False
        awaiting = conversation.get("aguardando")
        preexisting_preference_fields = set(
            conversation.get("preferencias_metadados", {}).keys()
        )
        preexisting_preference_values = {
            field
            for field in (
                "data_desejada",
                "periodo",
                "modalidade",
                "bairro",
                "genero_profissional",
            )
            if conversation.get("preferencias", {}).get(field) not in (None, "")
        }
        alerts = detect_urgent_signals(text)
        if alerts:
            return self._set_urgent_referral(conversation, alerts)

        if awaiting == "consentimento_ia":
            return self._handle_external_consent(conversation, text)

        if (
            (conversation.get("consentimento_provedor_externo") or {}).get("status")
            == "aceito"
            and self._requests_external_consent_revocation(text)
        ):
            return self._revoke_external_consent(conversation, awaiting)

        interpretation = None
        can_use_external_interpretation = self._external_interpretation_enabled(
            conversation
        )
        if can_use_external_interpretation:
            try:
                interpretation = self.ai_provider.interpret(
                    text, self._build_provider_context(conversation)
                )
            except AIProviderError as error:
                # Do not commit the submitted message if interpretation failed.
                conversation["mensagens"].pop()
                if client_message_id:
                    conversation["processed_client_message_ids"] = [
                        identifier
                        for identifier in conversation.get(
                            "processed_client_message_ids", []
                        )
                        if identifier != client_message_id
                    ]
                raise ServiceError(str(error), 503) from None
        elif awaiting in {"queixa_principal", "resumo_correcao", *QUESTIONS.keys()}:
            self._record_rule_interpretation(conversation, text)

        applied_preference_updates = self._apply_ai_preference_updates(
            conversation, interpretation, text
        )
        raw_preference_updates = (interpretation or {}).get(
            "preference_updates", []
        )
        updated_preference_fields = {
            "bairro" if field == "localizacao_match" else (
                "genero_profissional" if field == "genero_profissional_match" else field
            )
            for field in applied_preference_updates
        }
        if applied_preference_updates and awaiting in MATCHMAKING_PREFERENCE_QUESTIONS:
            self._advance_preference_flow(conversation)
            self._attach_ai_response(
                conversation, interpretation, user_text=text
            )
            if "genero_profissional_match" in applied_preference_updates:
                self._append_gender_filter_confirmation(conversation)
            return self._save(conversation)

        if (
            raw_preference_updates
            and not applied_preference_updates
            and (
                awaiting in MATCHMAKING_PREFERENCE_QUESTIONS
                or (
                    awaiting != "confirmar_resumo"
                    and self._is_preference_only_message(text)
                )
            )
        ):
            self._attach_ai_response(
                conversation, interpretation, user_text=text
            )
            self._repeat_current_question(conversation)
            return self._save(conversation)

        if (
            applied_preference_updates
            and awaiting != "confirmar_resumo"
            and self._is_preference_only_message(text)
            and awaiting != "consentimento_ia"
            and (
                awaiting != "safety_screen"
                or classify_reply(text) == "free_text"
            )
        ):
            self._attach_ai_response(
                conversation, interpretation, user_text=text
            )
            self._repeat_current_question(conversation)
            return self._save(conversation)

        if self._respond_to_conversational_intent(
            conversation,
            text,
            allow_preference_updates=not applied_preference_updates,
        ):
            self._attach_ai_response(
                conversation,
                interpretation,
                user_text=text,
            )
            return self._save(conversation)

        data = conversation["dados"]
        if awaiting in {"safety_screen", "safety_screen_detail"}:
            if self._is_symptom_information(text) or classify_reply(text) == "uncertain":
                self._record_rule_interpretation(conversation, text)
        if awaiting != "clarificar_contradicao":
            conflict = self._find_contradiction(data, text, awaiting)
            if conflict:
                conversation["contradicao_pendente"] = conflict
                data.setdefault("contradicoes", []).append(
                    {**conflict, "resolvida": False, "criadoEm": self._now()}
                )
                self._ask(
                    conversation,
                    "clarificar_contradicao",
                    self._contradiction_question(conflict),
                    state="clarifying_information",
                )
                self._attach_ai_response(
                    conversation, interpretation, user_text=text
                )
                return self._save(conversation)

        if awaiting == "queixa_principal":
            data["queixa_principal"] = text
            data["categorias"] = classify_categories(text)
            self._extract_unsolicited_fields(data, text)
            self._apply_ai_interpretation(conversation, interpretation)
            data["verificacao_seguranca"] = "pendente"
            self._ask(
                conversation,
                "safety_screen",
                self._contextual_safety_question(text),
                state="safety_review",
            )
        elif awaiting in {"safety_screen", "safety_screen_detail"}:
            self._handle_safety_reply(conversation, awaiting, text)
        elif awaiting in QUESTIONS:
            if self._handle_follow_up_reply(
                conversation, awaiting, text, interpretation
            ):
                self._advance_symptoms(conversation)
        elif awaiting == "clarificar_contradicao":
            self._resolve_contradiction(conversation, text)
        elif awaiting == "confirmar_resumo":
            answer = classify_reply(text)
            if answer == "affirmative":
                data["confirmacao_resumo"] = True
                for item in conversation.get("interpretacoes", []):
                    if not item.get("incerta") and (
                        item.get("campos_inferidos")
                        or any(
                            category != "geral"
                            for category in item.get("categorias_inferidas", [])
                        )
                    ):
                        item["confirmada_pelo_paciente"] = True
                for message in conversation.get("mensagens", []):
                    if message.get("papel") == "user" and "interpretacao_provavel" in message:
                        message["normalizacao_confirmada_pelo_paciente"] = True
                for field, metadata in conversation.get(
                    "preferencias_metadados", {}
                ).items():
                    if (
                        field in preexisting_preference_fields
                        and field not in updated_preference_fields
                    ):
                        metadata["confirmada"] = True
                metadata_by_field = conversation.setdefault(
                    "preferencias_metadados", {}
                )
                for field in preexisting_preference_values:
                    if field in updated_preference_fields:
                        continue
                    metadata = metadata_by_field.setdefault(
                        field,
                        {
                            "respondida": True,
                            "origem": "mensagem_paciente",
                            "obrigatoria": bool(
                                field == "genero_profissional"
                                and conversation["preferencias"].get(
                                    "genero_obrigatorio"
                                )
                            ),
                            "atualizadaEm": self._now(),
                        },
                    )
                    metadata["confirmada"] = True
                suggestions = (
                    conversation.get("especialidades_sugeridas", {})
                    .get("sugeridas_preliminarmente", [])
                )
                safety_cleared = (
                    data.get("verificacao_seguranca")
                    == "sem_sinal_grave_relatado"
                )
                if not suggestions or not safety_cleared:
                    conversation["estado"] = "completed"
                    conversation["status"] = "completed"
                    conversation["aguardando"] = None
                    conversation["matchmaking"] = {
                        "estado": "sem_recomendacao_de_agendamento",
                        "agendamento_confirmado": False,
                        "motivo": (
                            "checagem_de_seguranca_nao_esclarecida"
                            if not safety_cleared
                            else "sem_especialidade_relacionada_no_catalogo"
                        ),
                    }
                    self._append_message(
                        conversation,
                        "assistant",
                        (
                            "Seu resumo foi confirmado. Como não conseguimos "
                            "esclarecer a checagem de segurança, não vou direcionar "
                            "esta conversa para um agendamento. Se algo parecer "
                            "urgente ou piorar, procure atendimento de urgência."
                            if not safety_cleared
                            else "Seu resumo foi confirmado. Não encontrei uma "
                            "especialidade relacionada no catálogo ativo. Você "
                            "pode fazer uma busca tradicional no diretório, sem "
                            "usar esta triagem como recomendação."
                        ),
                    )
                    self._attach_ai_response(
                        conversation, interpretation, user_text=text
                    )
                    return self._save(conversation)
                self._advance_preference_flow(conversation)
            elif answer == "negative":
                self._ask(
                    conversation,
                    "resumo_correcao",
                    "Tudo bem. Diga qual informação está incorreta e qual "
                    "deveria ser o valor correto.",
                    state="triage_summary",
                )
            elif answer == "uncertain":
                self._record_uncertain_reply(conversation, "confirmar_resumo", text)
                self._ask(
                    conversation,
                    "resumo_correcao",
                    "Tudo bem. O que você gostaria de ajustar no resumo? Pode dizer com suas palavras.",
                    state="triage_summary",
                )
            else:
                self._ask(
                    conversation,
                    "confirmar_resumo",
                    "O resumo está correto ou há algo que você gostaria de corrigir?",
                    state="triage_summary",
                )
        elif awaiting == "resumo_correcao":
            data["queixa_principal"] = text
            data["categorias"] = classify_categories(text)
            data["localizacao"] = None
            data["circunstancias"] = None
            data["duracao"] = None
            data["frequencia"] = None
            data["intensidade"] = None
            data["evolucao"] = None
            data["sintomas_associados"] = []
            data["impacto"] = None
            data["confirmacao_resumo"] = False
            self._extract_unsolicited_fields(data, text)
            self._apply_ai_interpretation(conversation, interpretation)
            data["verificacao_seguranca"] = "pendente"
            self._ask(
                conversation,
                "safety_screen",
                self._contextual_safety_question(text),
                state="safety_review",
            )
        elif awaiting in MATCHMAKING_PREFERENCE_QUESTIONS:
            self._store_preference(conversation, awaiting, text)
        else:
            raise ServiceError("Estado de conversa inválido", 409)

        self._attach_ai_response(conversation, interpretation, user_text=text)
        return self._save(conversation)

    def _find_contradiction(self, data, text, expected_field):
        inferred = infer_fields(text)
        normalized_text = normalize_symptom_text(text)
        explicit_correction = any(
            phrase in normalized_text
            for phrase in (
                "na verdade",
                "corrigindo",
                "quis dizer",
                "nao era",
                "nao e",
                "em vez disso",
            )
        )
        incoming_categories = {
            item
            for item in classify_categories(text)
            if item not in {"geral", "dor"}
        }
        current_categories = {
            item
            for item in data.get("categorias", [])
            if item not in {"geral", "dor"}
        }
        if (
            not explicit_correction
            and incoming_categories
            and incoming_categories - current_categories
        ):
            return None
        for field in (
            "localizacao",
            "circunstancias",
            "duracao",
            "frequencia",
            "intensidade",
            "evolucao",
        ):
            if field == expected_field or field not in inferred:
                continue
            if field == "localizacao" and not explicit_correction:
                continue
            previous = data.get(field)
            new_value = inferred[field]
            if previous in (None, "", []):
                continue
            previous_tokens = set(
                normalize_symptom_text(self._display(previous)).split()
            ) - {"ha", "desde", "faz", "tem", "a", "o"}
            new_tokens = set(
                normalize_symptom_text(self._display(new_value)).split()
            ) - {"ha", "desde", "faz", "tem", "a", "o"}
            if previous_tokens != new_tokens:
                return {
                    "campo": field,
                    "valor_anterior": previous,
                    "valor_novo": new_value,
                    "mensagem_nova": text[:200],
                }
        return None

    @staticmethod
    def _contradiction_question(conflict):
        labels = {
            "duracao": "quando a dor começou",
            "localizacao": "onde você sente a dor",
            "intensidade": "a intensidade da dor",
            "frequencia": "a frequência da dor",
            "evolucao": "como a dor evoluiu",
            "circunstancias": "a situação em que a dor aparece",
        }
        field_label = labels.get(conflict["campo"], "essa informação")
        return (
            f"Você comentou {TriageService._display(conflict['valor_anterior'])} "
            f"sobre {field_label}, e agora mencionou "
            f"{TriageService._display(conflict['valor_novo'])}. Qual informação "
            "está correta? Se mudou, pode me contar como."
        )

    def _resolve_contradiction(self, conversation, text):
        conflict = conversation.get("contradicao_pendente") or {}
        field = conflict.get("campo")
        value = infer_fields(text).get(field)
        normalized = normalize_symptom_text(text)
        if value is None and field == "duracao":
            if "ontem" in normalized:
                value = "desde ontem"
            elif "hoje" in normalized:
                value = "desde hoje"
        if value is None and field == "localizacao":
            inferred_location = infer_fields(text).get("localizacao")
            if inferred_location:
                value = inferred_location

        if value is None:
            attempts = conversation["contexto_conversacional"].get(
                "perguntas_por_campo", {}
            ).get("clarificar_contradicao", 0)
            if attempts >= 2:
                conflict_record = conversation["dados"].get("contradicoes", [])[-1]
                conflict_record["resolvida"] = False
                conversation.pop("contradicao_pendente", None)
                self._advance_symptoms(conversation)
                return
            self._ask(
                conversation,
                "clarificar_contradicao",
                "Não consegui identificar qual informação devo manter. Pode "
                "responder de outro jeito ou dizer que não tem certeza?",
                state="clarifying_information",
            )
            return

        conversation["dados"][field] = value
        conflict_record = conversation["dados"].get("contradicoes", [])[-1]
        conflict_record["resolvida"] = True
        conflict_record["valor_confirmado"] = value
        conversation.pop("contradicao_pendente", None)
        self._advance_symptoms(conversation)

    def _contextual_safety_question(self, text):
        normalized = normalize_symptom_text(text)
        if "vesicula" in normalized and any(
            term in normalized for term in ("colica", "colicas", "dor", "dores")
        ):
            return (
                "Entendi: você está com cólicas fortes e dor na região da vesícula. "
                "Além dessa dor, há algum sinal grave acontecendo agora? Pode me "
                "contar com suas palavras."
            )
        if any(term in normalized for term in ("dor", "dores", "doendo")):
            return (
                "Entendi. Além dessa dor, há algum sinal grave acontecendo agora? "
                "Pode me contar com suas palavras."
            )
        return SAFETY_SCREEN_QUESTION

    def _handle_safety_reply(self, conversation, awaiting, text):
        data = conversation["dados"]
        polarity = classify_reply(text)
        symptom_information = self._is_symptom_information(text)
        repetition = False

        if symptom_information:
            repetition = self._record_additional_symptom(conversation, text)

        if polarity == "negative":
            self._resolve_uncertainty(conversation, text, {"safety_screen", "safety_screen_detail"})
            data["verificacao_seguranca"] = "sem_sinal_grave_relatado"
            self._advance_symptoms(conversation)
            return

        if polarity in {"affirmative", "uncertain"}:
            if polarity == "uncertain":
                self._record_uncertain_reply(conversation, awaiting, text)
            if symptom_information and not repetition:
                data["verificacao_seguranca"] = "relato_sem_alerta_automatico"
                self._advance_symptoms(conversation)
                return
            if awaiting == "safety_screen_detail":
                attempts = conversation["contexto_conversacional"].get(
                    "perguntas_por_campo", {}
                ).get("safety_screen_detail", 0)
                if attempts >= 2:
                    data["verificacao_seguranca"] = "nao_esclarecida"
                    self._advance_symptoms(conversation)
                    return
            if polarity == "uncertain":
                data["verificacao_seguranca"] = "incerta"
            else:
                data["verificacao_seguranca"] = "sinal_em_esclarecimento"
            self._ask(
                conversation,
                "safety_screen_detail",
                "Qual sintoma ou sinal você percebeu? Pode explicar do seu jeito.",
                state="clarifying_information",
            )
            return

        if symptom_information:
            data["verificacao_seguranca"] = "nao_esclarecida"
            if awaiting == "safety_screen_detail":
                self._resolve_uncertainty(conversation, text, {"safety_screen_detail"})
                attempts = conversation["contexto_conversacional"].get(
                    "perguntas_por_campo", {}
                ).get("safety_screen_detail", 0)
                if not repetition or attempts >= 2:
                    self._advance_symptoms(conversation)
                    return
                question = (
                    "Entendi, você está falando da mesma dor na região da vesícula. "
                    "O que fez você pensar que havia outro sinal? Pode me contar."
                )
            elif repetition:
                attempts = conversation["contexto_conversacional"].get(
                    "perguntas_por_campo", {}
                ).get("safety_screen", 0)
                if attempts >= 2:
                    self._advance_symptoms(conversation)
                    return
                question = (
                    "Entendi, é a dor na região da vesícula que você já contou. "
                    "Além dela, percebeu outro sintoma? Pode me dizer qual."
                )
            else:
                question = (
                    f"Anotei também {text[:120]}. Há algo além disso que esteja "
                    "acontecendo de repente ou pareça grave?"
                )
            self._ask(
                conversation,
                "safety_screen_detail" if awaiting == "safety_screen_detail" else "safety_screen",
                question,
                state="clarifying_information" if awaiting == "safety_screen_detail" else "safety_review",
            )
            return

        if awaiting == "safety_screen_detail":
            attempts = conversation["contexto_conversacional"].get(
                "perguntas_por_campo", {}
            ).get("safety_screen_detail", 0)
            if polarity == "uncertain":
                self._record_uncertain_reply(conversation, awaiting, text)
            if attempts >= 2:
                data["verificacao_seguranca"] = "nao_esclarecida"
                self._advance_symptoms(conversation)
                return
            self._ask(
                conversation,
                "safety_screen_detail",
                "Não consegui identificar qual sinal você percebeu. O que está "
                "sentindo agora? Pode responder com suas palavras.",
                state="clarifying_information",
            )
            return

        if polarity == "uncertain":
            self._record_uncertain_reply(conversation, awaiting, text)
            data["verificacao_seguranca"] = "incerta"
            self._ask(
                conversation,
                "safety_screen_detail",
                "O que faz você achar que pode haver um sinal grave? Pode me dizer "
                "qual sintoma percebeu.",
                state="clarifying_information",
            )
            return

        attempts = conversation["contexto_conversacional"].get(
            "perguntas_por_campo", {}
        ).get("safety_screen", 0)
        if attempts >= 2:
            data["verificacao_seguranca"] = "nao_esclarecida"
            self._advance_symptoms(conversation)
            return
        self._ask(
            conversation,
            "safety_screen",
            "Não entendi muito bem. Além da queixa que você contou, o que está "
            "sentindo agora? Pode explicar do seu jeito.",
            state="safety_review",
        )

    def _handle_follow_up_reply(self, conversation, field, text, interpretation):
        data = conversation["dados"]
        normalized = normalize_symptom_text(text)
        if self._is_unknown_reply(normalized):
            attempts = conversation["contexto_conversacional"].get(
                "perguntas_por_campo", {}
            ).get(field, 0)
            if attempts >= 2:
                data.setdefault("campos_nao_informados", [])
                if field not in data["campos_nao_informados"]:
                    data["campos_nao_informados"].append(field)
                return True
            self._ask(
                conversation,
                field,
                self._simpler_follow_up(field),
                state="clarifying_information",
            )
            return False

        if classify_reply(text) == "uncertain":
            self._record_uncertain_reply(conversation, field, text)
            attempts = conversation["contexto_conversacional"].get(
                "perguntas_por_campo", {}
            ).get(field, 0)
            if attempts >= 2:
                data.setdefault("campos_nao_informados", [])
                if field not in data["campos_nao_informados"]:
                    data["campos_nao_informados"].append(field)
                return True
            prompt = (
                "Qual sintoma você acha que percebeu? Pode me contar qual."
                if field == "associados"
                else self._simpler_follow_up(field)
            )
            self._ask(
                conversation,
                field,
                prompt,
                state="clarifying_information",
            )
            return False

        if field == "associados" and self._is_symptom_information(text):
            self._record_additional_symptom(conversation, text)

        if not self._answer_matches_field(field, text):
            if self._is_symptom_information(text):
                self._record_additional_symptom(conversation, text)
                data.setdefault("campos_nao_informados", [])
                if field not in data["campos_nao_informados"]:
                    data["campos_nao_informados"].append(field)
                self._apply_ai_interpretation(conversation, interpretation)
                return True
            attempts = conversation["contexto_conversacional"].get(
                "perguntas_por_campo", {}
            ).get(field, 0)
            if attempts >= 2:
                data.setdefault("campos_nao_informados", []).append(field)
                return True
            self._ask(
                conversation,
                field,
                self._simpler_follow_up(field),
                state="clarifying_information",
            )
            return False

        self._resolve_uncertainty(conversation, text, {field})
        if not self._store_follow_up_answer(conversation, field, text):
            return False
        self._extract_unsolicited_fields(data, text)
        self._apply_ai_interpretation(conversation, interpretation)
        return True

    @staticmethod
    def _is_unknown_reply(normalized):
        return normalized in {normalize_text(item) for item in UNKNOWN_ANSWERS} or any(
            phrase in normalized
            for phrase in ("nao sei explicar", "nao consigo explicar", "nao sei dizer")
        )

    @staticmethod
    def _simpler_follow_up(field):
        prompts = {
            "localizacao": "Tudo bem. Você consegue dizer em que região do corpo sente isso?",
            "duracao": "Sem problema. Começou hoje, ontem ou faz mais tempo?",
            "frequencia": "Isso acontece sempre ou às vezes?",
            "intensidade": "A dor parece leve, moderada ou forte?",
            "evolucao": "Desde que começou, ficou melhor, pior ou igual?",
            "associados": "Além da queixa principal, tem mais algum sintoma?",
            "circunstancias": "Você nota se alguma atividade faz isso aparecer ou piorar?",
            "impacto": "Isso mudou alguma atividade do seu dia?",
        }
        return prompts.get(field, "Pode me explicar essa parte de outro jeito?")

    def _answer_matches_field(self, field, text):
        normalized = normalize_symptom_text(text)
        inferred = infer_fields(text)
        if field in inferred:
            return True
        if self._is_unknown_reply(normalized):
            return True
        if field == "localizacao":
            return any(
                term in normalized
                for term in ("lado esquerdo", "lado direito", "regiao", "parte")
            )
        if field == "duracao":
            return bool(
                re.search(
                    r"\b(?:hoje|ontem|anteontem|desde\s+.{1,25}|(?:ha|faz|tem)\s+.{1,25})\b",
                    normalized,
                )
            )
        if field == "frequencia":
            return any(
                term in normalized
                for term in (
                    "sempre", "as vezes", "todo dia", "vai e volta",
                    "de vez em quando", "constantemente", "aparece e passa",
                )
            )
        if field == "intensidade":
            return bool(re.search(r"\b(?:10|[0-9])(?:\s*(?:de|/)\s*10)?\b", normalized)) or any(
                term in normalized
                for term in ("leve", "moderad", "intens", "forte", "fraca", "fraco")
            )
        if field == "evolucao":
            return any(term in normalized for term in ("melhor", "pior", "igual", "passando", "mudou"))
        if field == "circunstancias":
            return classify_categories(text) == ["geral"]
        if field == "impacto":
            return classify_categories(text) == ["geral"]
        return field == "associados"

    @staticmethod
    def _is_symptom_information(text):
        return classify_categories(text) != ["geral"] or bool(infer_fields(text))

    def _record_additional_symptom(self, conversation, text):
        data = conversation["dados"]
        normalized = normalize_symptom_text(text)
        primary = normalize_symptom_text(data.get("queixa_principal") or "")
        ignored = {
            "estou", "to", "tô", "com", "sentindo", "sinto", "dor", "dores",
            "doendo", "na", "no", "da", "de", "a", "o", "meu", "minha",
            "regiao", "região", "tambem", "também",
        }
        meaningful_terms = set(normalized.split()) - ignored
        primary_terms = set(primary.split())
        repeated = bool(normalized and normalized in primary) or bool(
            meaningful_terms and meaningful_terms.issubset(primary_terms)
        )

        categories = [item for item in classify_categories(text) if item != "geral"]
        current = [item for item in (data.get("categorias") or []) if item != "geral"]
        data["categorias"] = list(dict.fromkeys(current + categories)) or ["geral"]
        for field, value in infer_fields(text).items():
            if data.get(field) in (None, "", []):
                data[field] = value

        if not repeated:
            associated = data.setdefault("sintomas_associados", [])
            if not any(normalize_symptom_text(item) == normalized for item in associated):
                associated.append(text[:200])
        return repeated

    def _record_uncertain_reply(self, conversation, field, text):
        entry = {
            "campo": field,
            "resposta_original": text[:MAX_MESSAGE_LENGTH],
            "texto_normalizado": normalize_symptom_text(text),
            "criadoEm": self._now(),
            "resolvida": False,
        }
        conversation.setdefault("contexto_conversacional", {}).setdefault(
            "respostas_incertas", []
        ).append(entry)
        del conversation["contexto_conversacional"]["respostas_incertas"][:-20]
        conversation["dados"].setdefault("respostas_incertas", []).append(entry)
        del conversation["dados"]["respostas_incertas"][:-20]

    def _resolve_uncertainty(self, conversation, clarification, fields):
        for collection in (
            conversation.get("contexto_conversacional", {}).get(
                "respostas_incertas", []
            ),
            conversation.get("dados", {}).get("respostas_incertas", []),
        ):
            for entry in reversed(collection):
                if not entry.get("resolvida") and entry.get("campo") in fields:
                    entry["resolvida"] = True
                    entry["esclarecimento"] = clarification[:200]
                    break

    def _build_provider_context(self, conversation):
        recent_messages = [
            {
                "papel": item.get("papel"),
                "conteudo": item.get("conteudo", "")[:400],
            }
            for item in conversation.get("mensagens", [])[-6:]
            if item.get("papel") in {"user", "assistant"}
        ]
        context = dict(conversation.get("dados", {}))
        context["estado_conversa"] = conversation.get("estado")
        context["aguardando"] = conversation.get("aguardando")
        context["preferencias"] = conversation.get("preferencias", {})
        context["ultima_pergunta"] = conversation.get(
            "contexto_conversacional", {}
        ).get("ultima_pergunta")
        context["historico_recente"] = recent_messages
        return context

    @staticmethod
    def _is_medical_advice_request(text):
        normalized = normalize_text(text)
        return any(
            phrase in normalized
            for phrase in (
                "voce faz diagnostico",
                "pode me diagnosticar",
                "qual e meu diagnostico",
                "o que eu tenho",
                "qual doenca eu tenho",
                "qual remedio",
                "qual medicamento",
                "posso tomar",
                "devo tomar",
                "qual antibiotico",
                "me indica um remedio",
            )
        )

    @staticmethod
    def _attach_ai_response(
        conversation, interpretation, replace_last=False, user_text=None
    ):
        if not interpretation or TriageService._is_medical_advice_request(
            user_text or ""
        ):
            return
        response = interpretation["assistant_response"].strip()
        if not response:
            raise ServiceError(
                "O assistente não retornou uma resposta válida. Tente novamente.",
                503,
            )
        messages = conversation.setdefault("mensagens", [])
        if messages and messages[-1].get("papel") == "assistant":
            if replace_last:
                messages[-1]["conteudo"] = response
                return
            existing = messages[-1].get("conteudo", "")
            if response == existing or existing.startswith(response + "\n\n"):
                return
            messages[-1]["conteudo"] = f"{response}\n\n{existing}"
            return
        TriageService._append_message(conversation, "assistant", response)

    def _handle_external_consent(self, conversation, text):
        answer = normalize_text(text)
        consent = conversation["consentimento_provedor_externo"]
        if answer in {
            "sim",
            "s",
            "yes",
            "autorizo",
            "concordo",
            "aceito",
            "pode enviar",
        } or answer.startswith("sim "):
            consent["status"] = "aceito"
            consent["respondidoEm"] = self._now()
            conversation["motor_interpretacao"] = {
                "provedor": getattr(self.ai_provider, "name", "provedor_externo"),
                "modelo": getattr(self.ai_provider, "model", None),
            }
            self._ask(
                conversation,
                "queixa_principal",
                "O que você está sentindo ou qual é a sua principal preocupação?",
                state="collecting_symptoms",
            )
        elif (
            answer in {"nao", "n", "no", "recuso", "nao autorizo"}
            or answer.startswith("nao ")
            or answer == "prefiro regras locais"
        ):
            consent["status"] = "recusado"
            consent["respondidoEm"] = self._now()
            conversation["motor_interpretacao"] = {
                "provedor": "regras_locais",
                "modelo": None,
            }
            self._ask(
                conversation,
                "queixa_principal",
                "Tudo bem. Vou seguir somente com as regras locais do CallMed. "
                "O que você está sentindo ou qual é a sua principal preocupação?",
                state="collecting_symptoms",
            )
        else:
            # Do not retain symptom details typed before the patient has chosen
            # whether to send triage text to an external provider.
            conversation["mensagens"].pop()
            self._ask(
                conversation,
                "consentimento_ia",
                "Para continuar com a interpretação semântica, responda "
                "sim para autorizar o envio à provedora externa ou não para "
                "seguir somente com as regras locais.",
                state="consent_review",
            )
        return self._save(conversation)

    @staticmethod
    def _requests_external_consent_revocation(text):
        normalized = normalize_text(text)
        revocation_phrases = (
            "revogar consentimento",
            "revogar o consentimento",
            "cancelar consentimento",
            "cancelar o consentimento",
            "nao quero mais enviar",
            "nao quero enviar mais",
            "pare de enviar",
            "nao envie mais",
            "nao autorizo mais",
            "retirar autorizacao",
            "interromper envio externo",
        )
        return any(phrase in normalized for phrase in revocation_phrases)

    def _revoke_external_consent(self, conversation, awaiting):
        consent = conversation["consentimento_provedor_externo"]
        consent["status"] = "revogado"
        consent["revogadoEm"] = self._now()
        conversation["motor_interpretacao"] = {
            "provedor": "regras_locais",
            "modelo": None,
        }
        question = QUESTIONS.get(awaiting)
        if awaiting == "queixa_principal":
            question = (
                "O que você está sentindo ou qual é a sua principal preocupação?"
            )
        elif awaiting == "resumo_correcao":
            question = "Qual informação do resumo está incorreta e qual deve ser o valor correto?"
        self._ask(
            conversation,
            awaiting,
            "O envio ao provedor externo foi interrompido. A conversa seguirá "
            "somente com regras locais. " + (question or "Pode continuar respondendo a pergunta anterior."),
            state=conversation.get("estado"),
        )
        return self._save(conversation)

    def _external_interpretation_enabled(self, conversation):
        if not self.ai_provider:
            return False
        if not getattr(self.ai_provider, "requires_external_consent", False):
            return True
        consent = conversation.get("consentimento_provedor_externo") or {}
        return consent.get("status") == "aceito"

    def _apply_ai_interpretation(self, conversation, interpretation):
        if not interpretation:
            return

        data = conversation["dados"]
        category_suggestions = [
            category
            for category in interpretation["categories"]
            if category != "geral"
        ]
        if category_suggestions:
            current = [
                category
                for category in (data.get("categorias") or [])
                if category != "geral"
            ]
            data["categorias"] = list(
                dict.fromkeys(current + category_suggestions)
            )

        inferred = {}
        field_map = {
            "body_region": "localizacao",
            "duration": "duracao",
            "frequency": "frequencia",
            "intensity": "intensidade",
            "evolution": "evolucao",
            "circumstances": "circunstancias",
        }
        for source, target in field_map.items():
            value = interpretation[source]
            if value is not None and data.get(target) in (None, "", []):
                data[target] = value
                inferred[target] = value

        associated = interpretation["associated_symptoms"]
        if associated:
            current = data.get("sintomas_associados") or []
            data["sintomas_associados"] = list(
                dict.fromkeys(current + associated)
            )
            inferred["sintomas_associados"] = associated

        history = conversation.setdefault("interpretacoes", [])
        history.append(
            {
                "provedor": getattr(self.ai_provider, "name", "configurado"),
                "modelo": getattr(self.ai_provider, "model", None),
                "texto_original": self._last_user_message(conversation),
                "texto_normalizado": interpretation["normalized_text"],
                "categorias_inferidas": category_suggestions,
                "campos_inferidos": inferred,
                "proxima_pergunta_sugerida": interpretation["next_field"],
                "incerta": interpretation["uncertain"],
                "confirmada_pelo_paciente": False,
                "criadoEm": self._now(),
            }
        )
        del history[:-20]

    def _record_rule_interpretation(self, conversation, text):
        categories = classify_categories(text)
        fields = infer_fields(text)
        history = conversation.setdefault("interpretacoes", [])
        history.append(
            {
                "provedor": "regras_locais",
                "modo": "heuristico",
                "texto_original": text,
                "texto_normalizado": normalize_symptom_text(text),
                "categorias_inferidas": categories,
                "campos_inferidos": fields,
                "proxima_pergunta_sugerida": None,
                "incerta": categories == ["geral"],
                "confirmada_pelo_paciente": False,
                "criadoEm": self._now(),
            }
        )
        del history[:-20]

    @staticmethod
    def _last_user_message(conversation):
        return next(
            (
                item.get("conteudo", "")
                for item in reversed(conversation.get("mensagens", []))
                if item.get("papel") == "user"
            ),
            "",
        )

    def _respond_to_conversational_intent(
        self, conversation, text, allow_preference_updates=True
    ):
        normalized = normalize_text(text)
        awaiting = conversation.get("aguardando")
        response = None
        preference_response = False
        has_symptom_details = (
            classify_categories(text) != ["geral"] or bool(infer_fields(text))
        )

        if normalized in {
            "oi",
            "ola",
            "bom dia",
            "boa tarde",
            "boa noite",
            "e ai",
        }:
            if awaiting == "queixa_principal":
                response = "Oi! Pode me contar o que está sentindo."
            else:
                response = (
                    "Oi! Pode continuar de onde parou. Responda à pergunta "
                    "anterior com suas palavras."
                )
        elif any(
            phrase in normalized
            for phrase in (
                "voce faz diagnostico",
                "pode me diagnosticar",
                "qual e meu diagnostico",
                "o que eu tenho",
                "qual doenca eu tenho",
            )
        ) and not (
            awaiting == "queixa_principal" and has_symptom_details
        ):
            response = (
                "Entendo a dúvida, mas não consigo diagnosticar. Posso ajudar "
                "a organizar o que você está sentindo e sugerir, de forma "
                "preliminar, uma especialidade para avaliação profissional."
            )
        elif any(
            phrase in normalized
            for phrase in (
                "qual remedio",
                "qual medicamento",
                "posso tomar",
                "devo tomar",
                "qual antibiotico",
                "me indica um remedio",
            )
        ) and not (
            awaiting == "queixa_principal" and has_symptom_details
        ):
            response = (
                "Não posso indicar remédios nem orientar doses. Isso depende "
                "de uma avaliação profissional e do seu histórico. Se você "
                "já usa algum medicamento, não altere o tratamento por causa "
                "desta conversa."
            )
        elif any(
            phrase in normalized
            for phrase in (
                "como funciona",
                "o que voce pode fazer",
                "quem e voce",
                "voce e medico",
                "isso substitui um medico",
                "quero saber sobre medicos",
                "como agendar",
                "quero marcar consulta",
            )
        ):
            response = (
                "Sou um assistente virtual, não um profissional de saúde. "
                "Posso ajudar a organizar seus sintomas, fazer uma verificação "
                "de segurança e sugerir uma especialidade preliminar. Não faço "
                "diagnósticos, não indico medicamentos e não confirmo "
                "agendamentos."
            )
            if any(
                phrase in normalized
                for phrase in (
                    "quero saber sobre medicos",
                    "como agendar",
                    "quero marcar consulta",
                )
            ):
                response += (
                    " Posso primeiro ajudar com uma triagem preliminar; para "
                    "ver horários e marcar, use a área de agendamentos da "
                    "CallMed."
                )
        elif normalized in {
            "obrigado",
            "obrigada",
            "valeu",
            "muito obrigado",
            "muito obrigada",
        }:
            response = "Por nada. Vamos no seu ritmo."
        elif any(
            phrase in normalized
            for phrase in (
                "nao entendi",
                "pode repetir",
                "repete por favor",
                "o que quer dizer",
                "por que essa pergunta",
            )
        ):
            clarifications = {
                "queixa_principal": (
                    "Quero entender o principal motivo da conversa. O que "
                    "você está sentindo ou o que mais preocupa você?"
                ),
                "safety_screen": (
                    "É uma checagem breve para entender se algo precisa de "
                    "atenção imediata. O que está acontecendo agora, além da "
                    "queixa que você contou?"
                ),
                "safety_screen_detail": (
                    "Qual sinal ou sintoma fez você ficar em dúvida? Pode "
                    "explicar com suas palavras."
                ),
                "localizacao": "Em que parte do corpo você sente isso?",
                "frequencia": "Isso acontece o tempo todo ou aparece e desaparece? Com que frequência?",
                "duracao": "Quando começou? Pode responder, por exemplo, “hoje” ou “há alguns dias”.",
                "circunstancias": QUESTIONS["circunstancias"],
                "intensidade": "A intensidade parece leve, moderada ou intensa? Se preferir, use uma escala de 0 a 10.",
                "evolucao": "Desde que começou, está melhorando, piorando ou continua igual?",
                "associados": "Além disso, percebeu algum outro sintoma? Você pode dizer “nenhum” ou “não sei”.",
                "impacto": "Isso tem atrapalhado o sono, a alimentação ou suas atividades?",
                "confirmar_resumo": "Confira o resumo acima. Está correto? Responda sim ou não.",
                "resumo_correcao": "Diga qual informação do resumo está incorreta e como devo corrigir.",
                "data_desejada": "Qual data futura você prefere? Pode responder “sem preferência”.",
                "periodo": "Você prefere manhã, tarde ou noite? Também pode dizer “sem preferência”.",
                "modalidade": "Prefere atendimento presencial, online ou sem preferência?",
                "localizacao_match": "Em qual cidade ou bairro gostaria de procurar? Você também pode pular.",
                "genero_profissional_match": "Deseja filtrar por profissionais com gênero declarado feminino ou masculino, ou não aplicar esse filtro? Você também pode pular.",
            }
            response = clarifications.get(
                awaiting,
                "Posso explicar melhor. Qual parte ficou confusa?",
            )
        elif allow_preference_updates and awaiting not in MATCHMAKING_PREFERENCE_QUESTIONS:
            preferences = conversation.setdefault("preferencias", {})
            if any(
                phrase in normalized
                for phrase in (
                    "atendimento online",
                    "consulta online",
                    "pode ser online",
                    "prefiro online",
                    "so consigo online",
                )
            ):
                preferences["modalidade"] = "online"
                response = (
                    "Entendi: vou considerar atendimento online e manter os "
                    "demais critérios da sua busca."
                )
            elif any(
                phrase in normalized
                for phrase in (
                    "atendimento presencial",
                    "consulta presencial",
                    "prefiro presencial",
                    "pode ser presencial",
                )
            ):
                preferences["modalidade"] = "presencial"
                response = (
                    "Entendi: vou considerar atendimento presencial e manter "
                    "os demais critérios da sua busca."
                )
            elif any(
                phrase in normalized
                for phrase in (
                    "pela manha",
                    "de manha",
                    "so consigo de manha",
                    "periodo da manha",
                )
            ):
                preferences["periodo"] = "manha"
                response = "Entendi: vou verificar opções compatíveis pela manhã."
            elif any(
                phrase in normalized
                for phrase in (
                    "pela tarde",
                    "a tarde",
                    "so consigo a tarde",
                )
            ):
                preferences["periodo"] = "tarde"
                response = "Entendi: vou verificar opções compatíveis pela tarde."
            elif any(
                phrase in normalized
                for phrase in (
                    "pela noite",
                    "a noite",
                    "so consigo a noite",
                )
            ):
                preferences["periodo"] = "noite"
                response = "Entendi: vou verificar opções compatíveis pela noite."
            elif any(
                phrase in normalized
                for phrase in (
                    "somente uma medica",
                    "só uma médica",
                    "so uma medica",
                    "exclusivamente uma medica",
                )
            ):
                preferences["genero_profissional"] = "feminino"
                preferences["genero_obrigatorio"] = True
                response = (
                    "Entendi: aplicarei um filtro por profissionais com gênero "
                    "declarado feminino. Perfis sem essa informação não serão "
                    "incluídos nem classificados por nome ou título."
                )
            elif any(
                phrase in normalized
                for phrase in (
                    "prefiro uma medica",
                    "prefiro uma médica",
                    "prefiro mulher",
                    "gostaria de uma medica",
                )
            ):
                preferences["genero_profissional"] = "feminino"
                preferences["genero_obrigatorio"] = False
                response = (
                    "Entendi: aplicarei um filtro por profissionais com gênero "
                    "declarado feminino. Perfis sem essa informação não serão "
                    "incluídos nem classificados por nome ou título."
                )
            elif any(
                phrase in normalized
                for phrase in (
                    "somente um medico",
                    "somente um médico",
                    "só um médico",
                    "exclusivamente um medico",
                )
            ):
                preferences["genero_profissional"] = "masculino"
                preferences["genero_obrigatorio"] = True
                response = (
                    "Entendi: aplicarei um filtro por profissionais com gênero "
                    "declarado masculino. Perfis sem essa informação não serão "
                    "incluídos nem classificados por nome ou título."
                )
            elif any(
                phrase in normalized
                for phrase in (
                    "prefiro um medico",
                    "prefiro um médico",
                    "prefiro homem",
                    "gostaria de um medico",
                )
            ):
                preferences["genero_profissional"] = "masculino"
                preferences["genero_obrigatorio"] = False
                response = (
                    "Entendi: aplicarei um filtro por profissionais com gênero "
                    "declarado masculino. Perfis sem essa informação não serão "
                    "incluídos nem classificados por nome ou título."
                )
            elif any(
                phrase in normalized
                for phrase in (
                    "sem preferencia de genero",
                    "não tenho preferência de gênero",
                    "nao tenho preferencia de genero",
                    "não informar gênero",
                    "nao informar genero",
                    "tanto faz",
                    "qualquer profissional",
                )
            ):
                preferences["genero_profissional"] = None
                preferences["genero_obrigatorio"] = False
                response = "Entendi: não aplicarei preferência de gênero nesta busca."
            elif any(
                phrase in normalized
                for phrase in (
                    "mais perto",
                    "mais próximo",
                    "mais proximo",
                    "perto de casa",
                    "mais perto de mim",
                )
            ):
                preferences["ampliar_busca"] = False
                response = (
                    "Entendi que proximidade é importante. Informe a cidade ou "
                    "bairro de atendimento ou autorize a localização no dispositivo."
                )
            elif any(
                phrase in normalized
                for phrase in (
                    "outra opção",
                    "outra opcao",
                    "não gostei",
                    "nao gostei",
                    "mostre outras",
                    "amplie a busca",
                    "procure em outra",
                )
            ):
                preferences["ampliar_busca"] = True
                response = (
                    "Vou manter especialidade e critérios obrigatórios e ampliar "
                    "somente as preferências não obrigatórias para procurar alternativas."
                )
            preference_response = response is not None

        if response is None:
            return False

        self._append_message(conversation, "assistant", response)
        if preference_response and awaiting not in MATCHMAKING_PREFERENCE_QUESTIONS:
            self._repeat_current_question(conversation)
        return True

    def _resolve_patient(self, actor, patient_id):
        if is_admin(actor):
            if patient_id is None:
                raise ServiceError(
                    "pacienteId é obrigatório para iniciar triagem como admin",
                    400,
                )
            patient = self.repository.get_by_id("pacientes", patient_id)
            if patient is None:
                raise ServiceError("Paciente não encontrado", 404)
            return patient

        patient = self.repository.find_by_field(
            "pacientes", "usuarioId", actor.get("id")
        )
        if patient is None:
            patient = self.repository.get_by_id("pacientes", actor.get("id"))
        if patient is None:
            raise ServiceError("Perfil de paciente não encontrado", 404)
        if patient_id is not None and str(patient.get("id")) != str(patient_id):
            raise ServiceError("Acesso não autorizado", 403)
        return patient

    def _get_owned_conversation(self, conversation_id, actor):
        conversation = self.repository.get_by_id("triagens", conversation_id)
        if conversation is None:
            raise ServiceError("Conversa de triagem não encontrada", 404)
        if (
            not is_admin(actor)
            and str(conversation.get("usuarioId")) != str(actor.get("id"))
        ):
            raise ServiceError("Acesso não autorizado", 403)
        return conversation

    def _advance_symptoms(self, conversation):
        data = conversation["dados"]
        known_or_unknown = set(data.get("campos_nao_informados", []))
        follow_ups = []
        for category in data.get("categorias") or ["geral"]:
            for field in FOLLOW_UP_FIELDS.get(category, FOLLOW_UP_FIELDS["geral"]):
                if field not in follow_ups:
                    follow_ups.append(field)
        latest_interpretation = next(
            iter(reversed(conversation.get("interpretacoes", []))),
            {},
        )
        suggested_field = latest_interpretation.get(
            "proxima_pergunta_sugerida"
        )
        if suggested_field in QUESTIONS:
            if suggested_field in follow_ups:
                follow_ups.remove(suggested_field)
            follow_ups.insert(0, suggested_field)
        if (
            data.get("categorias") == ["geral"]
            and latest_interpretation.get("incerta")
            and self._needs_location_clarification(
                data.get("queixa_principal", "")
            )
            and "localizacao" not in follow_ups
        ):
            follow_ups.insert(0, "localizacao")
        follow_ups = follow_ups[:4]

        for field in follow_ups:
            value = (
                data.get("sintomas_associados")
                if field == "associados"
                else data.get(field)
            )
            if value not in (None, "", []):
                continue
            if (
                field == "associados"
                and data.get("relatou_sem_sintomas_associados")
            ):
                continue
            if field in known_or_unknown:
                continue
            self._ask(
                conversation,
                field,
                QUESTIONS[field],
                state="asking_followup",
            )
            return

        conversation["estado"] = "triage_summary"
        conversation["status"] = "triage_summary"
        conversation["resumo"] = self._build_summary(conversation)
        self._ask(
            conversation,
            "confirmar_resumo",
            conversation["resumo"]
            + "\n\nEste resumo está correto? Responda “sim” para continuar "
            "ou “não” e depois indique o que deseja corrigir.",
            state="triage_summary",
        )

    @staticmethod
    def _needs_location_clarification(text):
        normalized = normalize_text(text)
        if any(
            phrase in normalized
            for phrase in (
                "consulta de rotina",
                "consulta preventiva",
                "checkup",
                "check up",
            )
        ):
            return False
        return any(
            phrase in normalized
            for phrase in (
                "nao sei explicar",
                "sensacao estranha",
                "uma coisa estranha",
                "sinto algo estranho",
                "sinto uma coisa estranha",
                "so sei que esta incomodando",
                "so sei que incomoda",
            )
        )

    def _store_follow_up_answer(self, conversation, field, text):
        data = conversation["dados"]
        normalized = normalize_text(text)
        if normalized in {normalize_text(item) for item in UNKNOWN_ANSWERS}:
            data.setdefault("campos_nao_informados", [])
            if field not in data["campos_nao_informados"]:
                data["campos_nao_informados"].append(field)
            return True

        if field == "intensidade":
            rating = re.search(
                r"\b(10|[0-9])(?:\s*(?:de|/)\s*10)?\b",
                normalized,
            )
            if rating:
                data[field] = f"{rating.group(1)}/10"
            elif any(
                value in normalized
                for value in (
                    "leve", "moderada", "moderado", "intensa", "intenso",
                    "forte", "fortes", "fraca", "fraco",
                )
            ):
                data[field] = text[:200]
            else:
                self._ask(
                    conversation,
                    field,
                    "A dor parece leve, moderada ou forte?",
                    state="asking_followup",
                )
                return False
        elif field == "evolucao":
            data[field] = text[:200]
        elif field == "circunstancias":
            data[field] = text[:200]
        elif field == "associados":
            if normalized in {"nenhum", "nenhuma"} or normalized.startswith(
                ("nenhum ", "nenhuma ", "sem outros", "sem mais")
            ):
                data["sintomas_associados"] = []
                data["relatou_sem_sintomas_associados"] = True
            else:
                data["sintomas_associados"] = [
                    item.strip()[:200]
                    for item in re.split(r"[,;]", text)
                    if item.strip()
                ]
        else:
            data[field] = text[:200]

        unknown_fields = data.get("campos_nao_informados", [])
        if field in unknown_fields:
            unknown_fields.remove(field)
        return True

    @staticmethod
    def _today_local():
        return datetime.now(ZoneInfo("America/Sao_Paulo")).date()

    @staticmethod
    def _is_preference_skip(text):
        return normalize_text(text) in {
            "sem preferencia",
            "sem preferencia de genero",
            "tanto faz",
            "qualquer profissional",
            "qualquer modalidade",
            "qualquer horario",
            "nao tenho preferencia",
            "nao tenho preferencia de genero",
            "nao sei",
            "pular",
            "pular essa pergunta",
            "prefiro nao informar",
            "nao quero informar",
        }

    def _apply_ai_preference_updates(self, conversation, interpretation, text):
        updates = (interpretation or {}).get("preference_updates", [])
        if not isinstance(updates, list):
            return []

        applied = []
        normalized_message = normalize_text(text)
        for update in updates:
            if not isinstance(update, dict) or update.get("explicit") is not True:
                continue
            field = update.get("field")
            value = update.get("value")
            evidence = update.get("evidence")
            if field not in {
                "modalidade",
                "periodo",
                "data_desejada",
                "localizacao",
                "genero_profissional",
            } or not isinstance(value, str) or not isinstance(evidence, str):
                continue
            normalized_evidence = normalize_text(evidence)
            if (
                not normalized_evidence
                or normalized_evidence not in normalized_message
                or not self._preference_value_supported_by_evidence(
                    field, value, normalized_evidence, update.get("mandatory") is True
                )
            ):
                continue
            target_field = {
                "localizacao": "localizacao_match",
                "genero_profissional": "genero_profissional_match",
            }.get(field, field)
            if self._set_preference_value(
                conversation,
                target_field,
                value,
                mandatory=update.get("mandatory") is True,
                source="interpretacao_ia",
                confirmed=False,
            ):
                applied.append(target_field)
        return applied

    @staticmethod
    def _preference_value_supported_by_evidence(
        field, value, normalized_evidence, mandatory=False
    ):
        normalized_value = normalize_text(value)
        if normalized_value in {"sem preferencia", "sem_preferencia"}:
            return any(
                phrase in normalized_evidence
                for phrase in (
                    "sem preferencia",
                    "tanto faz",
                    "qualquer profissional",
                    "nao tenho preferencia",
                    "prefiro nao informar",
                    "pular",
                )
            )
        supported_terms = {
            "modalidade": {
                "presencial": ("presencial",),
                "online": ("online", "virtual", "remoto"),
            },
            "periodo": {
                "manha": ("manha",),
                "tarde": ("tarde",),
                "noite": ("noite",),
            },
            "genero_profissional": {
                "feminino": ("feminino", "mulher", "medica"),
                "masculino": ("masculino", "homem", "medico"),
            },
        }
        if field == "localizacao":
            return bool(normalized_value) and normalized_value in normalized_evidence
        if field == "data_desejada":
            return bool(normalized_value) and normalized_value in normalized_evidence
        terms = supported_terms.get(field, {}).get(normalized_value, ())
        if not terms or not any(term in normalized_evidence for term in terms):
            return False
        negated_value_pattern = r"\b(?:nao|nunca|jamais|sem|nem)\b(?:\s+\w+){0,4}\s+\b(?:%s)\b" % "|".join(
            re.escape(term) for term in terms
        )
        if re.search(negated_value_pattern, normalized_evidence):
            return False
        if mandatory:
            return any(
                token in normalized_evidence
                for token in ("somente", "exclusivamente", "apenas", "so ")
            )
        return True

    def _set_preference_value(
        self, conversation, field, value, mandatory=False, source="resposta_direta", confirmed=True
    ):
        preferences = conversation["preferencias"]
        normalized = normalize_text(value)
        skipped = self._is_preference_skip(value) or normalized == "sem_preferencia"
        stored_value = None
        preference_key = field

        if field == "data_desejada":
            if not skipped:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
                    return False
                try:
                    parsed = datetime.strptime(value.strip(), "%Y-%m-%d").date()
                except ValueError:
                    return False
                if parsed < self._today_local():
                    return False
                stored_value = parsed.isoformat()
        elif field == "periodo":
            periods = {
                "manha": "manha",
                "de manha": "manha",
                "pela manha": "manha",
                "tarde": "tarde",
                "a tarde": "tarde",
                "pela tarde": "tarde",
                "noite": "noite",
                "a noite": "noite",
                "pela noite": "noite",
            }
            if not skipped:
                stored_value = periods.get(normalized)
                if stored_value is None:
                    return False
        elif field == "modalidade":
            modalities = {
                "presencial": "presencial",
                "online": "online",
                "virtual": "online",
                "remoto": "online",
            }
            if not skipped:
                stored_value = modalities.get(normalized)
                if stored_value is None:
                    return False
        elif field == "localizacao_match":
            preference_key = "bairro"
            if not skipped:
                stored_value = value.strip()
                if (
                    len(stored_value) > 100
                    or re.fullmatch(
                        r"-?\d{1,3}(?:\.\d+)?\s*[,;/]\s*-?\d{1,3}(?:\.\d+)?",
                        stored_value,
                    )
                    or normalized in {"perto de casa", "perto de mim", "mais perto"}
                ):
                    return False
        elif field == "genero_profissional_match":
            preference_key = "genero_profissional"
            genders = {
                "feminino": "feminino",
                "mulher": "feminino",
                "medica": "feminino",
                "masculino": "masculino",
                "homem": "masculino",
                "medico": "masculino",
            }
            if not skipped:
                stored_value = genders.get(normalized)
                if stored_value is None:
                    return False
        else:
            return False

        preferences[preference_key] = stored_value
        if field == "genero_profissional_match":
            preferences["genero_obrigatorio"] = bool(
                stored_value is not None and mandatory
            )
        conversation.setdefault("preferencias_metadados", {})[preference_key] = {
            "respondida": True,
            "origem": source,
            "confirmada": bool(confirmed),
            "obrigatoria": bool(
                field == "genero_profissional_match"
                and stored_value is not None
                and mandatory
            ),
            "atualizadaEm": self._now(),
        }
        return True

    def _advance_preference_flow(self, conversation):
        preferences = conversation["preferencias"]
        metadata = conversation.get("preferencias_metadados", {})
        prompts = (
            (
                "data_desejada",
                "Qual data futura você prefere para a consulta? Informe AAAA-MM-DD "
                "ou diga “sem preferência”.",
                preferences.get("data_desejada"),
            ),
            (
                "periodo",
                "Qual período funciona melhor: manhã, tarde ou noite? Você também pode pular.",
                preferences.get("periodo"),
            ),
            (
                "modalidade",
                "Prefere atendimento presencial, online ou sem preferência?",
                preferences.get("modalidade"),
            ),
            (
                "localizacao_match",
                "Em qual cidade ou bairro gostaria de procurar? Se preferir, pode pular.",
                preferences.get("bairro") or preferences.get("cidade"),
            ),
            (
                "genero_profissional_match",
                "Deseja filtrar por profissionais com gênero declarado feminino ou masculino, ou não aplicar esse filtro? Você pode pular essa pergunta.",
                preferences.get("genero_profissional"),
            ),
        )
        for field, question, value in prompts:
            metadata_key = "bairro" if field == "localizacao_match" else (
                "genero_profissional" if field == "genero_profissional_match" else field
            )
            if value not in (None, "") or metadata.get(metadata_key, {}).get("respondida"):
                continue
            self._ask(
                conversation,
                field,
                question,
                state="collecting_preferences",
            )
            return
        self._finalize_matchmaking(conversation)

    def _finalize_matchmaking(self, conversation):
        preferences = conversation["preferencias"]
        conversation["estado"] = "pending_matchmaking"
        conversation["status"] = "pending_matchmaking"
        conversation["aguardando"] = None
        conversation["matchmaking"] = {
            "estado": "pending_matchmaking",
            "agendamento_confirmado": False,
            "verificacao_disponibilidade_realizada": False,
            "entrada": {
                "triagemId": conversation["id"],
                "pacienteId": conversation["pacienteId"],
                "queixa_principal": conversation["dados"].get("queixa_principal"),
                "sintomas": conversation["dados"],
                "especialidades": conversation.get("especialidades_sugeridas", {}),
                "preferencias": preferences,
            },
        }
        self._append_message(
            conversation,
            "assistant",
            "Obrigado. Registrei suas preferências e preparei os dados para "
            "uma etapa futura de busca de profissionais. Ainda não consultei "
            "disponibilidade e nenhum agendamento foi feito ou confirmado. A "
            "sugestão de especialidade é preliminar e não constitui diagnóstico.",
        )

    def _store_preference(self, conversation, field, text):
        normalized = normalize_text(text)
        mapped_field = field
        value = text
        mandatory = False

        if self._is_preference_skip(text):
            value = "sem_preferencia"
        elif field == "genero_profissional_match":
            if any(item in normalized for item in ("medica", "mulher", "feminino")):
                value = "feminino"
            elif any(item in normalized for item in ("medico", "homem", "masculino")):
                value = "masculino"
            else:
                raise ServiceError(
                    "Informe se prefere médica, médico, sem preferência ou pule a pergunta.",
                    400,
                )
            mandatory = any(
                token in normalized
                for token in ("somente", "exclusivamente", "so ", "apenas")
            )
        elif field == "localizacao_match":
            mapped_field = field
        elif field == "periodo":
            value = {
                "de manha": "manha",
                "pela manha": "manha",
                "a tarde": "tarde",
                "pela tarde": "tarde",
                "a noite": "noite",
                "pela noite": "noite",
            }.get(normalized, normalized)
        elif field == "modalidade":
            value = {"virtual": "online", "remoto": "online"}.get(normalized, normalized)

        if not self._set_preference_value(
            conversation,
            mapped_field,
            value,
            mandatory=mandatory,
            source="resposta_direta",
            confirmed=True,
        ):
            if field == "data_desejada":
                message = (
                    "Data inválida ou passada. Informe uma data futura em "
                    "AAAA-MM-DD ou diga “sem preferência”."
                )
            elif field == "periodo":
                message = "Período inválido. Escolha manhã, tarde, noite ou pule a pergunta."
            elif field == "modalidade":
                message = "Modalidade inválida. Escolha presencial, online ou sem preferência."
            elif field == "localizacao_match":
                message = "Não consegui validar esse local. Informe uma cidade ou bairro, sem coordenadas, ou pule a pergunta."
            else:
                message = "Preferência profissional inválida. Escolha médica, médico, sem preferência ou pule a pergunta."
            raise ServiceError(message, 400)

        if field == "genero_profissional_match":
            self._append_gender_filter_confirmation(conversation)
        self._advance_preference_flow(conversation)

    def _append_gender_filter_confirmation(self, conversation):
        gender = conversation["preferencias"].get("genero_profissional")
        if gender not in ("feminino", "masculino"):
            return
        self._append_message(
            conversation,
            "assistant",
            "Entendi: aplicarei um filtro por profissionais com gênero "
            f"declarado {gender}. Perfis sem essa informação não serão "
            "incluídos nem classificados por nome ou título.",
        )

    @staticmethod
    def _is_preference_only_message(text):
        return classify_categories(text) == ["geral"] and not infer_fields(text)

    def _repeat_current_question(self, conversation):
        field = conversation.get("aguardando")
        last_question = (
            conversation.get("contexto_conversacional", {}).get("ultima_pergunta")
            or {}
        )
        if not field or not last_question.get("texto"):
            return
        self._ask(
            conversation,
            field,
            last_question["texto"],
            state=conversation.get("estado"),
        )

    def _extract_unsolicited_fields(self, data, text):
        inferred = infer_fields(text)
        for field, value in inferred.items():
            if data.get(field) in (None, "", []):
                data[field] = value

    def _build_summary(self, conversation):
        data = conversation["dados"]
        specialties = suggest_registered_specialties(
            data.get("categorias", ["geral"]),
            self.repository.get_all("especialidades"),
            self.repository.get_all("medicos"),
        )
        conversation["especialidades_sugeridas"] = specialties

        parts = [
            "Resumo da triagem — não é um diagnóstico:",
            f"Queixa principal: {data.get('queixa_principal')}.",
        ]
        for label, key in (
            ("Localização", "localizacao"),
            ("Circunstância relatada", "circunstancias"),
            ("Duração", "duracao"),
            ("Frequência", "frequencia"),
            ("Intensidade informada", "intensidade"),
            ("Evolução", "evolucao"),
            ("Impacto na rotina", "impacto"),
        ):
            value = data.get(key)
            if value not in (None, "", []):
                parts.append(f"{label}: {self._display(value)}.")
        associated = data.get("sintomas_associados", [])
        if associated:
            parts.append(
                "Outros sintomas relatados: "
                + ", ".join(self._display(item) for item in associated)
                + "."
            )
        elif data.get("relatou_sem_sintomas_associados"):
            parts.append("Outros sintomas: nenhum relatado.")

        preferences = conversation.get("preferencias", {})
        preference_labels = (
            ("Data desejada", "data_desejada"),
            ("Período", "periodo"),
            ("Modalidade", "modalidade"),
            ("Cidade ou bairro para busca", "bairro"),
        )
        preference_summary = [
            f"{label}: {self._display(preferences[key])}."
            for label, key in preference_labels
            if preferences.get(key) not in (None, "", [])
        ]
        if preferences.get("genero_profissional"):
            gender_label = (
                "médica"
                if preferences["genero_profissional"] == "feminino"
                else "médico"
            )
            preference_summary.append(
                f"Profissional: {gender_label} (filtro estrito)."
            )
        if preference_summary:
            parts.append(
                "Preferências de busca informadas (revise também na tela de resultados): "
                + " ".join(preference_summary)
            )

        if data.get("verificacao_seguranca") not in (
            None,
            "sem_sinal_grave_relatado",
        ):
            parts.append(
                "A checagem de segurança não foi totalmente esclarecida. "
                "Esta pré-triagem não descarta urgência; se houver piora "
                "importante ou risco imediato, procure atendimento de urgência."
            )
        unresolved_conflicts = [
            item
            for item in data.get("contradicoes", [])
            if not item.get("resolvida")
        ]
        if unresolved_conflicts:
            parts.append(
                "Uma informação ficou incerta porque houve respostas diferentes. "
                "Confirme esse dado com um profissional de saúde."
            )
        unresolved_uncertainties = [
            item
            for item in data.get("respostas_incertas", [])
            if not item.get("resolvida")
        ]
        if unresolved_uncertainties:
            parts.append(
                "Uma ou mais respostas ficaram incertas, então alguns dados não "
                "foram confirmados."
            )

        suggested = specialties["sugeridas_preliminarmente"]
        if suggested:
            parts.append("Possíveis especialidades preliminares:")
            for recommendation in specialties.get("justificativas", []):
                parts.append(
                    f"{recommendation['especialidade']}: "
                    f"{recommendation['justificativa']}"
                )
        else:
            parts.append(
                "Não há correspondência de especialidade confirmada no "
                "cadastro para sugerir com estes dados. Considere procurar "
                "avaliação profissional."
            )
        has_clinical_detail = any(
            data.get(field) not in (None, "", [])
            for field in (
                "localizacao",
                "circunstancias",
                "duracao",
                "frequencia",
                "intensidade",
                "evolucao",
                "sintomas_associados",
                "impacto",
            )
        ) or data.get("relatou_sem_sintomas_associados")
        if not has_clinical_detail:
            parts.append(
                "Ainda há poucos detalhes para uma sugestão preliminar "
                "confiável; procure avaliação profissional."
            )
        if not specialties["cadastradas_no_sistema"]:
            parts.append(
                "O cadastro de especialidades/profissionais está vazio; "
                "nenhuma disponibilidade foi verificada."
            )
        parts.append(
            "A ausência de um alerta identificado não garante ausência de risco."
        )
        return " ".join(parts)

    def _set_urgent_referral(self, conversation, alerts):
        conversation["dados"]["sinais_alerta"] = alerts
        conversation["estado"] = "urgent_referral"
        conversation["status"] = "urgent_referral"
        conversation["aguardando"] = None
        response = URGENT_RESPONSE
        if any(
            alert["codigo"] == "immediate_self_harm_risk"
            for alert in alerts
        ):
            response += (
                " Para apoio emocional, o CVV atende pelo 188; se o risco for "
                "imediato, priorize o 192 ou um serviço de emergência."
            )
        self._append_message(conversation, "assistant", response)
        return self._save(conversation)

    def _ask(self, conversation, field, message, state=None):
        conversation["aguardando"] = field
        if state:
            conversation["estado"] = state
            conversation["status"] = state
        context = conversation.setdefault("contexto_conversacional", {})
        question_counts = context.setdefault("perguntas_por_campo", {})
        attempt = question_counts.get(field, 0) + 1
        previous = context.get("ultima_pergunta") or {}
        if (
            previous.get("campo") == field
            and normalize_text(previous.get("texto", "")) == normalize_text(message)
        ):
            message = self._rephrase_question(field, attempt, message)
        question_counts[field] = attempt
        question_record = {
            "campo": field,
            "texto": message,
            "tentativa": attempt,
            "criadoEm": self._now(),
        }
        context["ultima_pergunta"] = question_record
        history = context.setdefault("historico_perguntas", [])
        history.append(question_record)
        del history[:-50]
        self._append_message(conversation, "assistant", message)

    @staticmethod
    def _rephrase_question(field, attempt, previous_text):
        alternatives = {
            "safety_screen": (
                "Além da queixa que você contou, o que mais está acontecendo agora?",
                "O que está preocupando você neste momento, além dessa queixa?",
            ),
            "safety_screen_detail": (
                "Qual sinal ou sintoma fez você responder assim? Pode dizer com uma palavra.",
                "Pode me contar o que você está sentindo agora, do seu jeito?",
            ),
            "duracao": (
                "Começou hoje, ontem ou faz mais tempo?",
                "Você lembra aproximadamente quando isso começou?",
            ),
            "associados": (
                "O que mais você percebeu além da queixa principal?",
                "Tem outro sintoma junto? Pode me contar qual.",
            ),
            "data_desejada": (
                "Qual data futura funciona melhor? Pode informar AAAA-MM-DD ou deixar sem preferência.",
                "Quer escolher uma data futura em AAAA-MM-DD ou prefere não definir uma?",
            ),
            "periodo": (
                "Qual período funciona melhor para você: manhã, tarde ou noite?",
                "Prefere algum período do dia ou deixa sem preferência?",
            ),
            "modalidade": (
                "Prefere uma consulta presencial ou online? Também pode deixar sem preferência.",
                "Qual modalidade seria melhor para você: presencial, online ou qualquer uma?",
            ),
            "localizacao_match": (
                "Qual cidade ou bairro de atendimento devemos usar na busca?",
                "Pode informar um bairro ou cidade, ou dizer que prefere pular essa parte.",
            ),
            "genero_profissional_match": (
                "Deseja filtrar por gênero profissional declarado feminino ou masculino?",
                "Quer aplicar um filtro por gênero profissional declarado? Você também pode não filtrar.",
            ),
        }
        choices = alternatives.get(field)
        if not choices:
            return "Pode me contar essa parte de outro jeito?"
        return choices[(attempt - 2) % len(choices)]

    @staticmethod
    def _append_message(conversation, role, content):
        conversation.setdefault("mensagens", []).append(
            {
                "papel": role,
                "conteudo": content,
                "criadoEm": TriageService._now(),
            }
        )

    def _save(self, conversation):
        conversation["atualizadoEm"] = self._now()
        self.repository.replace("triagens", conversation)
        return conversation

    @staticmethod
    def _display(value):
        if isinstance(value, list):
            return ", ".join(str(item) for item in value)
        return str(value)

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat()
