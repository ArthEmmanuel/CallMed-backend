import re
import unicodedata
from datetime import date as calendar_date, datetime, timezone
from typing import Any

from pymongo.errors import DuplicateKeyError

from repositories.data_repository import DataRepository
from services.authorization import is_admin, user_role
from services.errors import ServiceError
from services.helpers import (
    deduplicate_demo_doctors,
    is_demo_professional,
    is_hidden_professional,
    owns_profile,
)
from services.modality import normalize_modalities
from services.professional_gender import normalize_professional_gender


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
OBJECT_ID_PATTERN = re.compile(r"^[0-9a-fA-F]{24}$")
TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
ACCESSIBILITY_DEFAULTS = {
    "fontSize": "default",
    "lineSpacing": "normal",
    "theme": "callmed",
    "contrast": "normal",
    "colorPalette": "standard",
    "reduceMotion": False,
    "underlineLinks": False,
    "readableFont": False,
}
ACCESSIBILITY_OPTIONS = {
    "fontSize": {"default", "small", "medium", "large", "very-large"},
    "lineSpacing": {"normal", "comfortable", "wide"},
    "theme": {"callmed", "light", "dark"},
    "contrast": {"normal", "high", "enhanced"},
    "colorPalette": {"standard", "colorblind"},
}
ACCESSIBILITY_BOOLEAN_OPTIONS = {"reduceMotion", "underlineLinks", "readableFont"}


class DirectoryService:
    def __init__(self, repository: DataRepository):
        self.repository = repository

    def list_records(self, collection: str, actor: dict[str, Any]):
        if collection == "pacientes" and not is_admin(actor):
            raise ServiceError("Acesso não autorizado", 403)
        records = self.repository.get_all(collection)
        if is_admin(actor):
            return records
        if collection == "medicos":
            public_records = [
                item
                for item in deduplicate_demo_doctors(records)
                if str(item.get("status", "")).strip().casefold() == "ativo"
            ]
            for item in public_records:
                item.pop("nomeOriginalDemo", None)
                # Profissional demonstrativo continua identificado e nunca verificado.
                item.setdefault("isDemo", is_demo_professional(item))
                item["verificado"] = bool(
                    item.get("crmValidado") is True
                    or str(item.get("validacaoCrm", "")).strip().casefold() == "validado"
                ) and not is_demo_professional(item)
                if not (
                    item.get("crmValidado") is True
                    or str(item.get("validacaoCrm", "")).strip().casefold() == "validado"
                ):
                    item.pop("crm", None)
            return public_records
        if collection == "clinicas":
            return [
                item
                for item in records
                if str(item.get("status", "ativo")).strip().casefold() == "ativo"
            ]
        return records

    def list_active_specialties(self):
        result = []
        for item in self.repository.get_all("especialidades"):
            if str(item.get("status", "ativo")).strip().casefold() != "ativo":
                continue
            name = item.get("nome") or item.get("name") or item.get("especialidade")
            if not isinstance(name, str) or not name.strip():
                continue
            result.append(
                {
                    "id": item.get("id"),
                    "nome": name.strip(),
                    "status": "ativo",
                    **{
                        key: item[key]
                        for key in ("descricao", "description")
                        if isinstance(item.get(key), str) and item[key].strip()
                    },
                }
            )
        return result

    def save_record(
        self,
        collection: str,
        payload: dict[str, Any],
        actor: dict[str, Any],
        truthy_status: bool = False,
    ):
        if not isinstance(payload, dict):
            raise ServiceError("Os dados devem ser um objeto JSON", 400)
        records = self.repository.get_all(collection)
        supplied_id = payload.get("id")
        record_id = self._parse_id(supplied_id) if supplied_id is not None else None

        if record_id is None:
            record = dict(payload)
            record["id"] = self._next_numeric_id(records)
            record.setdefault("status", "ativo")
            self._authorize_create(collection, record, actor)
            if collection == "medicos":
                self._normalize_doctor_updates(record)
                if not record.get("modalidades"):
                    record.setdefault("modalidades", ["PRESENCIAL"])
                    record.setdefault("modalidade", "PRESENCIAL")
            self._validate_profile(collection, record, creating=True)
            self.repository.insert(collection, record)
        else:
            record = self.repository.get_by_id(collection, record_id)
            if record is None:
                raise ServiceError(f"{self._label(collection)} não encontrado", 404)
            self._authorize_record(collection, record, actor, read=False)
            self._apply_updates(collection, record, payload, actor)
            self.repository.replace(collection, record)

        status_code = (
            201 if supplied_id is None else 200
        ) if not truthy_status else (201 if not supplied_id else 200)
        return record, status_code

    def get_record(
        self,
        collection: str,
        record_id: int | str,
        label: str,
        actor: dict[str, Any],
        read: bool = False,
    ):
        parsed_id = self._parse_id(record_id)
        record = self.repository.get_by_id(collection, parsed_id)
        if record is None:
            raise ServiceError(f"{label} não encontrado", 404)
        self._authorize_record(collection, record, actor, read=read)
        return record

    def update_record(
        self,
        collection: str,
        record_id: int | str,
        payload: dict[str, Any],
        label: str,
        actor: dict[str, Any],
    ):
        if not isinstance(payload, dict) or not payload:
            raise ServiceError("Informe os dados que deseja atualizar", 400)
        record = self.get_record(
            collection, record_id, label, actor, read=False
        )
        previous_agenda = record.get("agenda")
        self._apply_updates(collection, record, payload, actor)
        if (
            collection == "medicos"
            and "agenda" in payload
            and previous_agenda != record.get("agenda")
        ):
            self._validate_agenda_preserves_appointments(record)
        self.repository.replace(collection, record)
        return record

    def delete_record(
        self,
        collection: str,
        record_id: int | str,
        label: str,
        response_key: str | None = None,
        message: str | None = None,
        actor: dict[str, Any] | None = None,
    ):
        record = self.get_record(
            collection,
            record_id,
            label,
            actor or {},
            read=False,
        )
        self.repository.delete(collection, record["id"])
        if response_key:
            return {"mensagem": message or f"{label} excluído", response_key: record}
        return {"mensagem": message or f"{label} excluído"}

    def list_history(self, actor):
        self._require_admin(actor)
        return self.repository.get_all("historico")

    def create_history(self, payload, actor):
        self._require_admin(actor)
        if not isinstance(payload, dict):
            raise ServiceError("Os dados do histórico devem ser um objeto JSON", 400)
        records = self.repository.get_all("historico")
        record = dict(payload)
        record["id"] = self._next_numeric_id(records)
        self.repository.insert("historico", record)
        return record

    def get_history(self, history_id, actor):
        self._require_admin(actor)
        return self.get_record(
            "historico", history_id, "Registro de histórico", actor
        )

    def update_history(self, history_id, payload, actor):
        self._require_admin(actor)
        if not isinstance(payload, dict) or not payload:
            raise ServiceError("Informe os dados que deseja atualizar", 400)
        record = self.get_history(history_id, actor)
        protected_fields = {"id", "_id"}
        record.update(
            {
                key: value
                for key, value in payload.items()
                if key not in protected_fields
            }
        )
        self.repository.replace("historico", record)
        return record

    def delete_history(self, history_id, actor):
        self._require_admin(actor)
        return self.delete_record(
            "historico",
            history_id,
            "Registro de histórico",
            actor=actor,
        )

    def get_settings(self, actor):
        self._require_admin(actor)
        return self.repository.get_document("config")

    def update_settings(self, payload, actor):
        self._require_admin(actor)
        if not isinstance(payload, dict) or not payload:
            raise ServiceError("Informe as configurações que deseja atualizar", 400)
        settings = self.repository.get_document("config")
        settings.update(payload)
        self.repository.save_document("config", settings)
        return settings

    def replace_settings(self, payload, actor):
        self._require_admin(actor)
        if not isinstance(payload, dict) or not payload:
            raise ServiceError("Informe as configurações que deseja salvar", 400)
        current = self.repository.get_document("config")
        settings = dict(payload)
        if "id" in current:
            settings["id"] = current["id"]
        self.repository.replace_document("config", settings)
        return settings

    def delete_settings(self, actor):
        self._require_admin(actor)
        if not self.repository.delete_document("config"):
            raise ServiceError("Configuração não encontrada", 404)
        return {"mensagem": "Configuração excluída"}

    def list_user_settings(self, actor):
        records = self.repository.get_all("configuracoes_usuario")
        if is_admin(actor):
            return records
        return [
            record
            for record in records
            if self._setting_owner_id(record) == str(actor.get("id"))
        ]

    def create_user_setting(self, payload, actor):
        if not isinstance(payload, dict) or not payload:
            raise ServiceError(
                "Os dados da configuração devem ser um objeto JSON", 400
            )

        record = {
            key: value
            for key, value in payload.items()
            if key not in {"id", "_id", "usuarioId", "usuario_id", "userId"}
        }
        owner_id = actor.get("id")
        if is_admin(actor):
            requested_owner = (
                payload.get("usuarioId")
                or payload.get("usuario_id")
                or payload.get("userId")
            )
            if requested_owner is not None:
                owner = self.repository.get_by_id("usuarios", requested_owner)
                if owner is None:
                    raise ServiceError("Usuário vinculado não encontrado", 404)
                owner_id = owner["id"]
        record["id"] = self._next_numeric_id(
            self.repository.get_all("configuracoes_usuario")
        )
        record["usuarioId"] = owner_id
        self.repository.insert("configuracoes_usuario", record)
        return record

    def get_user_setting(self, setting_id, actor):
        record = self.repository.get_by_id(
            "configuracoes_usuario", self._parse_id(setting_id)
        )
        if record is None:
            raise ServiceError("Configuração do usuário não encontrada", 404)
        self._authorize_user_setting(record, actor)
        return record

    def update_user_setting(self, setting_id, payload, actor):
        if not isinstance(payload, dict) or not payload:
            raise ServiceError("Informe os dados que deseja atualizar", 400)
        record = self.get_user_setting(setting_id, actor)
        record.update(
            {
                key: value
                for key, value in payload.items()
                if key not in {"id", "_id", "usuarioId", "usuario_id", "userId"}
            }
        )
        self.repository.replace("configuracoes_usuario", record)
        return record

    def delete_user_setting(self, setting_id, actor):
        record = self.get_user_setting(setting_id, actor)
        self.repository.delete("configuracoes_usuario", record["id"])
        return {"mensagem": "Configuração do usuário excluída"}

    def get_accessibility_preferences(self, actor):
        record = self._find_accessibility_preferences(actor)
        if record is None:
            return {"preferences": None, "updatedAt": None}
        return {
            "preferences": record.get("preferences"),
            "updatedAt": record.get("updatedAt"),
        }

    def save_accessibility_preferences(self, payload, actor):
        if not isinstance(payload, dict) or set(payload) != {"preferences"}:
            raise ServiceError(
                "Envie somente o objeto preferences com as configurações de acessibilidade",
                400,
            )
        values = payload["preferences"]
        if not isinstance(values, dict) or not values:
            raise ServiceError("Informe as preferências de acessibilidade", 400)

        record = self._find_accessibility_preferences(actor)
        preferences = dict(
            record.get("preferences") or ACCESSIBILITY_DEFAULTS if record else ACCESSIBILITY_DEFAULTS
        )
        for key, value in values.items():
            if key in ACCESSIBILITY_OPTIONS:
                if not isinstance(value, str) or value not in ACCESSIBILITY_OPTIONS[key]:
                    raise ServiceError(f"Valor inválido para {key}", 400)
            elif key in ACCESSIBILITY_BOOLEAN_OPTIONS:
                if not isinstance(value, bool):
                    raise ServiceError(f"Valor inválido para {key}", 400)
            else:
                raise ServiceError(f"Preferência não permitida: {key}", 400)
            preferences[key] = value

        now = datetime.now(timezone.utc).isoformat()
        if record is None:
            record = {
                "id": self._next_numeric_id(
                    self.repository.get_all("configuracoes_usuario")
                ),
                "usuarioId": actor["id"],
                "tipo": "acessibilidade",
            }
            record.update({"preferences": preferences, "updatedAt": now})
            try:
                self.repository.insert("configuracoes_usuario", record)
            except DuplicateKeyError:
                record = self._find_accessibility_preferences(actor)
                if record is None:
                    raise
                record.update({"preferences": preferences, "updatedAt": now})
                self.repository.replace("configuracoes_usuario", record)
        else:
            record.update(
                {
                    "tipo": "acessibilidade",
                    "preferences": preferences,
                    "updatedAt": now,
                }
            )
            self.repository.replace("configuracoes_usuario", record)
        return {"preferences": preferences, "updatedAt": now}

    def _find_accessibility_preferences(self, actor):
        # A collection tem indice unico por usuario. Registros legados podem nao
        # ter o campo "tipo"; reaproveita-los evita DuplicateKeyError no insert.
        return next(
            (
                record
                for record in self.repository.get_all("configuracoes_usuario")
                if self._setting_owner_id(record) == str(actor.get("id"))
            ),
            None,
        )

    def get_professional_profile(self, actor: dict[str, Any]):
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        if user_role(actor) != "medico":
            raise ServiceError("Perfil disponível somente para profissionais", 403)
        doctor = self._find_actor_doctor(actor)
        return self._enrich_professional_profile(doctor)

    def update_professional_profile(self, payload: dict[str, Any], actor: dict[str, Any]):
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        if user_role(actor) != "medico":
            raise ServiceError("Perfil disponível somente para profissionais", 403)
        if not isinstance(payload, dict) or not payload:
            raise ServiceError("Informe os dados que deseja atualizar", 400)
        doctor = self._find_actor_doctor(actor)
        previous_email = doctor.get("email")
        if "email" in payload and isinstance(payload["email"], str):
            candidate_email = payload["email"].strip().casefold()
            if candidate_email != str(previous_email or "").strip().casefold():
                existing_user = self.repository.find_by_field("usuarios", "email", candidate_email)
                if existing_user and str(existing_user.get("id")) != str(actor.get("id")):
                    raise ServiceError("E-mail já cadastrado", 409)
        updated = self.update_record(
            "medicos",
            doctor["id"],
            payload,
            "Médico",
            actor,
        )
        user = self.repository.get_by_id("usuarios", actor.get("id"))
        if user is not None:
            user_changed = False
            for field in ("nome", "email", "telefone"):
                if field in payload and updated.get(field) is not None:
                    user[field] = updated[field]
                    user_changed = True
            if user_changed:
                self.repository.replace("usuarios", user)
        return self._enrich_professional_profile(updated)

    def request_professional_validation(self, payload: dict[str, Any], actor: dict[str, Any]):
        if actor is None:
            raise ServiceError("Autenticação necessária", 401)
        if user_role(actor) != "medico":
            raise ServiceError("Solicitação disponível somente para profissionais", 403)
        if not isinstance(payload, dict) or not payload:
            raise ServiceError("Informe os dados que deseja enviar para validação", 400)
        doctor = self._find_actor_doctor(actor)
        requested_crm = payload.get("crm")
        requested_specialty = payload.get("especialidade")
        justificativa = payload.get("justificativa", payload.get("observacoes", ""))
        if requested_crm is None and requested_specialty is None:
            raise ServiceError(
                "Informe o CRM ou especialidade para solicitar validação", 400
            )
        if requested_crm is not None and (not isinstance(requested_crm, str) or not requested_crm.strip()):
            raise ServiceError("CRM inválido", 400)
        if requested_specialty is not None:
            if not isinstance(requested_specialty, str) or not requested_specialty.strip():
                raise ServiceError("Especialidade inválida", 400)
            self._validate_specialties({"especialidade": requested_specialty.strip()})
        if not isinstance(justificativa, str):
            raise ServiceError("Justificativa inválida", 400)

        pending = doctor.get("alteracoesPendentes")
        if not isinstance(pending, list):
            pending = []
        request_entry = {
            "id": self._next_numeric_id(pending),
            "crm": requested_crm.strip() if isinstance(requested_crm, str) else None,
            "especialidade": requested_specialty.strip() if isinstance(requested_specialty, str) else None,
            "justificativa": justificativa.strip()[:500],
            "status": "pendente_validacao",
            "solicitadoEm": datetime.now(timezone.utc).isoformat(),
        }
        pending.append(request_entry)
        doctor["alteracoesPendentes"] = pending
        self.repository.replace("medicos", doctor)
        return {
            "mensagem": "Solicitação enviada para validação administrativa",
            "solicitacao": request_entry,
            "perfil": self._enrich_professional_profile(doctor),
        }

    def _find_actor_doctor(self, actor: dict[str, Any]):
        doctor = next(
            (
                item for item in self.repository.get_all("medicos")
                if owns_profile(item, actor)
            ),
            None,
        )
        if doctor is None:
            raise ServiceError("Perfil profissional não encontrado", 404)
        return doctor

    def _enrich_professional_profile(self, doctor: dict[str, Any]):
        profile = dict(doctor)
        clinics = [
            item for item in self.repository.get_all("clinicas")
            if str(item.get("status", "ativo")).strip().casefold() == "ativo"
        ]
        profile["clinicasDisponiveis"] = [
            {
                "id": clinic.get("id"),
                "nome": clinic.get("nome") or clinic.get("name"),
                "cidade": clinic.get("cidade"),
                "bairro": clinic.get("bairro"),
                "endereco": clinic.get("endereco") or clinic.get("localizacao"),
            }
            for clinic in clinics
            if clinic.get("id") is not None and (clinic.get("nome") or clinic.get("name"))
        ]
        profile["crmValidado"] = bool(
            profile.get("crmValidado") is True
            or str(profile.get("validacaoCrm", "")).strip().casefold() == "validado"
        )
        return profile

    def get_doctor_for_availability(self, doctor_id, actor):
        doctor = self.get_record(
            "medicos",
            doctor_id,
            "Médico",
            actor,
            read=True,
        )
        if (
            not is_admin(actor)
            and (
                str(doctor.get("status", "")).strip().casefold() != "ativo"
                or is_hidden_professional(doctor)
            )
        ):
            raise ServiceError("Profissional não encontrado", 404)
        return doctor

    def _authorize_create(self, collection, record, actor):
        if collection not in {"pacientes", "medicos"}:
            if not is_admin(actor):
                raise ServiceError("Acesso não autorizado", 403)
            return
        if is_admin(actor):
            user_id = record.get("usuarioId")
            if user_id is not None:
                user = self.repository.get_by_id("usuarios", user_id)
                if user is None:
                    raise ServiceError("Usuário vinculado não encontrado", 404)
                record["usuarioId"] = user["id"]
                if self.repository.find_by_field(
                    collection, "usuarioId", user["id"]
                ):
                    raise ServiceError("Este usuário já possui um perfil", 409)
            return

        required_role = "paciente" if collection == "pacientes" else "medico"
        if user_role(actor) != required_role:
            raise ServiceError("Acesso não autorizado", 403)
        if self.repository.find_by_field(collection, "usuarioId", actor["id"]):
            raise ServiceError("Este usuário já possui um perfil", 409)
        record["usuarioId"] = actor["id"]
        record["nome"] = record.get("nome") or actor.get("nome")
        record["email"] = record.get("email") or actor.get("email")

    def _authorize_record(self, collection, record, actor, read):
        if is_admin(actor):
            return
        if collection == "medicos" and read:
            return
        if collection == "especialidades" and read:
            return
        if collection not in {"pacientes", "medicos"}:
            raise ServiceError("Acesso não autorizado", 403)

        required_role = "paciente" if collection == "pacientes" else "medico"
        if not owns_profile(record, actor) or user_role(actor) != required_role:
            raise ServiceError("Acesso não autorizado", 403)

    def _apply_updates(self, collection, record, payload, actor):
        immutable_fields = {
            "id", "_id", "usuarioId", "senha", "tipo", "tipoClinica", "papel",
        }
        admin_review_fields = {"crmValidado", "validacaoCrm"}
        if collection == "medicos":
            admin_review_fields.update(
                {
                    "status", "crm", "especialidade", "especialidades",
                    "especialidadeIds", "isDemo", "is_demo", "demo", "origem",
                    "dataOrigin", "perfilDemonstrativo", "alteracoesPendentes",
                }
            )
        if not is_admin(actor) and (
            immutable_fields | admin_review_fields
        ).intersection(payload):
            raise ServiceError("Não é permitido alterar campos protegidos", 403)
        if is_admin(actor) and payload.get("usuarioId") is not None:
            related_user = self.repository.get_by_id(
                "usuarios", payload["usuarioId"]
            )
            if related_user is None:
                raise ServiceError("Usuário vinculado não encontrado", 404)
            record["usuarioId"] = related_user["id"]
        updates = {
            key: value
            for key, value in payload.items()
            if key not in immutable_fields
            and (is_admin(actor) or key not in admin_review_fields)
        }
        if collection == "medicos":
            self._normalize_doctor_updates(updates)
        record.update(updates)
        if collection == "medicos" and any(
            key in payload
            for key in ("especialidade", "especialidades", "especialidadeIds")
        ):
            self._validate_specialties(record)
        if collection == "medicos" and "agenda" in payload:
            self._validate_agenda(record.get("agenda"))
        if collection == "medicos" and any(
            key in payload
            for key in ("clinicaId", "clinicaIds", "clinicasIds")
        ):
            self._validate_clinics(record)
            self._sync_doctor_clinic_names(record)
        self._validate_profile(collection, record, creating=False)

    @staticmethod
    def _normalize_doctor_updates(updates: dict[str, Any]):
        if "generoProfissional" in updates:
            gender = updates["generoProfissional"]
            if gender is not None and not isinstance(gender, str):
                raise ServiceError("Gênero profissional inválido", 400)
            if isinstance(gender, str):
                updates["generoProfissional"] = (
                    normalize_professional_gender(gender) or gender.strip() or None
                )

        if "idiomas" in updates:
            raw_langs = updates["idiomas"]
            if isinstance(raw_langs, str):
                updates["idiomas"] = [
                    item.strip() for item in raw_langs.split(",") if item.strip()
                ]
            elif isinstance(raw_langs, list):
                if not all(isinstance(item, str) for item in raw_langs):
                    raise ServiceError("Idiomas deve ser uma lista de textos", 400)
                updates["idiomas"] = [item.strip() for item in raw_langs if item.strip()]
            else:
                raise ServiceError("Formato inválido para idiomas", 400)

        if "modalidades" in updates or "modalidade" in updates:
            # Fonte única de verdade: PRESENCIAL / ONLINE (services.modality).
            raw_mod = updates.get("modalidades", updates.get("modalidade"))
            if isinstance(raw_mod, list) and any(
                not isinstance(item, (str, dict)) for item in raw_mod
            ):
                raise ServiceError("Modalidade inválida", 400)
            normalized_mods = normalize_modalities(raw_mod, strict=True)
            if not normalized_mods:
                raise ServiceError(
                    "Informe ao menos uma modalidade: PRESENCIAL ou ONLINE", 400
                )
            updates["modalidades"] = normalized_mods
            # alias legado mantido canônico e consistente.
            updates["modalidade"] = (
                normalized_mods if len(normalized_mods) > 1 else normalized_mods[0]
            )

        if "fotoUrl" in updates or "foto" in updates:
            photo = updates.get("fotoUrl", updates.get("foto"))
            if photo is None:
                photo = ""
            if not isinstance(photo, str):
                raise ServiceError("URL da foto inválida", 400)
            photo = photo.strip()
            if photo:
                if len(photo) > 700_000:
                    raise ServiceError("A foto excede o tamanho máximo permitido", 400)
                lowered = photo.casefold()
                is_http = lowered.startswith(("https://", "http://", "/"))
                is_data_img = bool(
                    re.match(
                        r"^data:image/(?:png|jpe?g|webp|gif);base64,[a-z0-9+/=]+$",
                        lowered,
                    )
                )
                if not (is_http or is_data_img):
                    raise ServiceError(
                        "Foto deve ser uma URL http(s) válida ou imagem PNG/JPEG/WebP", 400
                    )
            updates["fotoUrl"] = photo
            updates["foto"] = photo

        for text_field, max_len in (
            ("biografia", 2000),
            ("formacao", 1500),
            ("experiencia", 1500),
            ("cidade", 120),
            ("bairro", 120),
            ("localizacao", 240),
            ("endereco", 240),
        ):
            if text_field in updates:
                value = updates[text_field]
                if value is None:
                    updates[text_field] = ""
                elif not isinstance(value, str):
                    raise ServiceError(f"{text_field} inválido", 400)
                else:
                    updates[text_field] = value.strip()[:max_len]

        if "locaisAtendimento" in updates:
            raw_places = updates["locaisAtendimento"]
            if isinstance(raw_places, str):
                updates["locaisAtendimento"] = [
                    line.strip() for line in raw_places.splitlines() if line.strip()
                ]
            elif isinstance(raw_places, list):
                cleaned = []
                for item in raw_places:
                    if isinstance(item, str) and item.strip():
                        cleaned.append(item.strip()[:240])
                    elif isinstance(item, dict) and str(item.get("nome", "")).strip():
                        cleaned.append(
                            {
                                "nome": str(item.get("nome", "")).strip()[:160],
                                "endereco": str(item.get("endereco", "")).strip()[:240],
                                "cidade": str(item.get("cidade", "")).strip()[:120],
                            }
                        )
                    elif item not in (None, ""):
                        raise ServiceError("Local de atendimento inválido", 400)
                updates["locaisAtendimento"] = cleaned
            else:
                raise ServiceError("locaisAtendimento inválido", 400)

    def _sync_doctor_clinic_names(self, record: dict[str, Any]):
        ids = []
        for field in ("clinicaId", "clinicaIds", "clinicasIds"):
            val = record.get(field)
            if isinstance(val, list):
                ids.extend(val)
            elif val is not None:
                ids.append(val)
        unique_ids = list(dict.fromkeys(item for item in ids if item not in (None, "")))
        if unique_ids:
            names = []
            for cid in unique_ids:
                clinic = self.repository.get_by_id("clinicas", cid)
                if clinic:
                    name = clinic.get("nome") or clinic.get("name")
                    if name:
                        names.append(name)
            record["clinicaIds"] = unique_ids
            if len(unique_ids) == 1:
                record["clinicaId"] = unique_ids[0]
            if names:
                record["clinicaNome"] = ", ".join(names)

    def _validate_profile(self, collection, record, creating):
        if collection == "pacientes":
            if creating and not str(record.get("nome", "")).strip():
                raise ServiceError("Nome do paciente é obrigatório", 400)
        elif collection == "medicos":
            if creating and not str(record.get("nome", "")).strip():
                raise ServiceError("Nome do médico é obrigatório", 400)
            if creating and not str(record.get("especialidade", "")).strip():
                raise ServiceError("Especialidade do médico é obrigatória", 400)
            if creating:
                self._validate_specialties(record)
                self._validate_clinics(record)
                if record.get("agenda") is not None:
                    self._validate_agenda(record["agenda"])
            if "perfil" in record and not isinstance(record["perfil"], dict):
                raise ServiceError("Perfil do médico deve ser um objeto", 400)
            if "status" in record and str(record["status"]).strip().casefold() not in {
                "ativo", "inativo", "pendente_validacao",
            }:
                raise ServiceError("Status profissional inválido", 400)
            if "crmValidado" in record and not isinstance(record["crmValidado"], bool):
                raise ServiceError("crmValidado deve ser verdadeiro ou falso", 400)
            if record.get("crmValidado") and not str(record.get("crm", "")).strip():
                raise ServiceError("Informe o CRM antes de marcá-lo como validado", 400)
            if record.get("crmValidado") and is_demo_professional(record):
                raise ServiceError("Um cadastro de demonstração não pode validar CRM", 400)

        email = record.get("email")
        if email is not None:
            if not isinstance(email, str) or not EMAIL_PATTERN.fullmatch(email.strip()):
                raise ServiceError("E-mail inválido", 400)
            record["email"] = email.strip().casefold()
            existing = self.repository.find_by_field(
                collection, "email", record["email"]
            )
            if existing and str(existing.get("id")) != str(record.get("id")):
                raise ServiceError("E-mail já cadastrado", 409)

    def _validate_specialties(self, record):
        catalog = [
            item for item in self.repository.get_all("especialidades")
            if str(item.get("status", "ativo")).strip().casefold() == "ativo"
        ]
        by_name = {
            self._normalize_catalog_name(
                item.get("nome") or item.get("name") or item.get("especialidade")
            ): item
            for item in catalog
        }
        by_id = {str(item.get("id")): item for item in catalog if item.get("id") is not None}
        values = [record.get("especialidade")]
        for field in ("especialidades", "especialidadeIds"):
            extra = record.get(field)
            if isinstance(extra, list):
                values.extend(extra)
            elif extra:
                values.append(extra)
        for value in values:
            if not value:
                continue
            if isinstance(value, dict):
                identifier = value.get("id") or value.get("_id")
                name = value.get("nome") or value.get("name") or value.get("especialidade")
            elif isinstance(value, str):
                identifier = value if value in by_id else None
                name = value if identifier is None else None
            else:
                raise ServiceError("Especialidade inválida", 400)
            registered = by_id.get(str(identifier)) if identifier is not None else None
            if registered is None and name:
                registered = by_name.get(self._normalize_catalog_name(name))
            if registered is None:
                raise ServiceError(
                    "Toda especialidade profissional precisa existir no catálogo ativo",
                    400,
                )

    def _validate_clinics(self, record):
        values = []
        for field in ("clinicaId", "clinicaIds", "clinicasIds"):
            value = record.get(field)
            if isinstance(value, list):
                values.extend(value)
            elif value is not None:
                values.append(value)
        for clinic_id in values:
            clinic = self.repository.get_by_id("clinicas", clinic_id)
            if clinic is None or str(clinic.get("status", "ativo")).strip().casefold() != "ativo":
                raise ServiceError("A clínica vinculada não existe ou está inativa", 400)

    @staticmethod
    def _normalize_catalog_name(value):
        normalized = unicodedata.normalize("NFKD", str(value or "").casefold())
        return "".join(
            character for character in normalized
            if not unicodedata.combining(character)
        ).strip()

    @classmethod
    def _validate_agenda(cls, agenda):
        if not isinstance(agenda, (dict, list)):
            raise ServiceError("Agenda deve ser um objeto JSON ou uma lista de agendas", 400)
        if not agenda:
            return
        if isinstance(agenda, dict):
            entries = agenda.get("porClinica", agenda.get("agendas"))
            defaults = {
                key: value for key, value in agenda.items()
                if key not in {"porClinica", "agendas"}
            }
            entries = entries if isinstance(entries, list) else [agenda]
        else:
            entries = agenda
            defaults = {}
        for item in entries:
            if not isinstance(item, dict):
                raise ServiceError("Cada agenda precisa ser um objeto", 400)
            entry = {**defaults, **item}
            # modalidade da disponibilidade canônica; unknown rejeitado
            for _mod_field in ("modalidade", "modalidades"):
                _mv = entry.get(_mod_field)
                if _mv in (None, "", []):
                    continue
                _items = _mv if isinstance(_mv, list) else [_mv]
                _canon = normalize_modalities(_items, strict=True)
                if not _canon:
                    raise ServiceError("Modalidade de agenda inválida; use PRESENCIAL ou ONLINE", 400)
            duration = entry.get("duracaoConsultaMinutos")
            if duration is not None and (
                isinstance(duration, bool)
                or not isinstance(duration, int)
                or not 5 <= duration <= 240
            ):
                raise ServiceError("Duração de consulta deve ser de 5 a 240 minutos", 400)
            schedule = (
                entry.get("horariosSemana")
                or entry.get("horariosPorDia")
                or entry.get("diasSemana")
            )
            if schedule is not None and not isinstance(schedule, dict):
                raise ServiceError("horariosSemana precisa mapear os dias para faixas de horário", 400)
            for windows in (schedule or {}).values():
                if not isinstance(windows, list):
                    raise ServiceError("Cada dia da agenda precisa conter uma lista de faixas", 400)
                for window in windows:
                    if not isinstance(window, dict):
                        raise ServiceError("Faixa de horário precisa conter inicio e fim", 400)
                    start = window.get("inicio")
                    end = window.get("fim")
                    if (
                        not isinstance(start, str)
                        or not TIME_PATTERN.fullmatch(start)
                        or not isinstance(end, str)
                        or not TIME_PATTERN.fullmatch(end)
                        or end <= start
                    ):
                        raise ServiceError("Faixa de horário inválida", 400)
            blocks = entry.get("bloqueios", [])
            if not isinstance(blocks, list):
                raise ServiceError("bloqueios precisa ser uma lista", 400)
            for block in blocks:
                if not isinstance(block, dict) or not isinstance(block.get("data"), str):
                    raise ServiceError("Cada bloqueio precisa informar a data", 400)
                has_start = block.get("inicio") is not None
                has_end = block.get("fim") is not None
                if has_start != has_end or (
                    has_start
                    and (
                        not isinstance(block.get("inicio"), str)
                        or not TIME_PATTERN.fullmatch(block["inicio"])
                        or not isinstance(block.get("fim"), str)
                        or not TIME_PATTERN.fullmatch(block["fim"])
                        or block["fim"] <= block["inicio"]
                    )
                ):
                    raise ServiceError("Bloqueio de agenda inválido", 400)

    def _validate_agenda_preserves_appointments(self, doctor):
        agenda = doctor.get("agenda")
        if isinstance(agenda, list):
            raw_entries, defaults = agenda, {}
        elif isinstance(agenda, dict):
            raw_entries = agenda.get("porClinica", agenda.get("agendas"))
            defaults = {
                key: value for key, value in agenda.items()
                if key not in {"porClinica", "agendas"}
            }
            if not isinstance(raw_entries, list):
                raw_entries = [agenda]
        else:
            raw_entries, defaults = [], {}
        entries = [
            {**defaults, **entry}
            for entry in raw_entries
            if isinstance(entry, dict)
            and not entry.get("porClinica")
            and not entry.get("agendas")
        ]

        clinic_ids = doctor.get("clinicaIds") or doctor.get("clinicasIds") or []
        if not isinstance(clinic_ids, list):
            clinic_ids = [clinic_ids]
        if doctor.get("clinicaId") is not None:
            clinic_ids.append(doctor["clinicaId"])
        clinic_ids = list(dict.fromkeys(str(item) for item in clinic_ids if item is not None))
        doctor_clinic = doctor.get("clinicaId")
        if doctor_clinic is None and len(clinic_ids) == 1:
            doctor_clinic = clinic_ids[0]

        active_statuses = {
            "pendente", "pendente_confirmacao", "agendado", "confirmado",
            "confirmada", "reagendado", "reagendada",
        }
        today = calendar_date.today()
        day_names = ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo")
        for appointment in self.repository.get_all("agendamentos"):
            if str(appointment.get("medicoId", appointment.get("medico_id"))) != str(doctor.get("id")):
                continue
            status = str(appointment.get("status", "pendente_confirmacao")).strip().casefold()
            if status not in active_statuses:
                continue
            try:
                date_value = calendar_date.fromisoformat(str(appointment.get("data", ""))[:10])
            except ValueError:
                continue
            if date_value < today:
                continue
            appointment_date = date_value.isoformat()
            start_text = str(appointment.get("hora", appointment.get("horario", "")))
            if not TIME_PATTERN.fullmatch(start_text):
                continue
            appointment_start = int(start_text[:2]) * 60 + int(start_text[3:])
            appointment_clinic = appointment.get("clinicaId", appointment.get("clinica_id"))
            fits = False
            for entry in entries:
                entry_clinic = entry.get("clinicaId", doctor_clinic)
                if clinic_ids and entry_clinic is not None and str(entry_clinic) not in clinic_ids:
                    continue
                if clinic_ids and len(clinic_ids) > 1 and entry_clinic is None:
                    continue
                if appointment_clinic is not None and str(entry_clinic) != str(appointment_clinic):
                    continue
                if appointment_clinic is None and entry_clinic is not None and len(clinic_ids) > 1:
                    continue
                schedule = entry.get("horariosSemana") or entry.get("horariosPorDia") or entry.get("diasSemana")
                if not isinstance(schedule, dict):
                    continue
                windows = schedule.get(str(date_value.isoweekday()), schedule.get(day_names[date_value.weekday()], []))
                if not isinstance(windows, list):
                    continue
                duration = appointment.get("duracaoMinutos")
                if isinstance(duration, bool) or not isinstance(duration, int) or duration <= 0:
                    duration = entry.get("duracaoConsultaMinutos")
                if isinstance(duration, bool) or not isinstance(duration, int) or duration <= 0:
                    continue
                appointment_end = appointment_start + duration
                valid_windows = [
                    window for window in windows
                    if isinstance(window, dict)
                    and isinstance(window.get("inicio"), str)
                    and TIME_PATTERN.fullmatch(window["inicio"])
                    and isinstance(window.get("fim"), str)
                    and TIME_PATTERN.fullmatch(window["fim"])
                ]
                has_window = any(
                    int(window["inicio"][:2]) * 60 + int(window["inicio"][3:]) <= appointment_start
                    and appointment_end <= int(window["fim"][:2]) * 60 + int(window["fim"][3:])
                    for window in valid_windows
                )
                step = entry.get("duracaoConsultaMinutos")
                aligned = (
                    isinstance(step, int)
                    and not isinstance(step, bool)
                    and step > 0
                    and any(
                        int(window["inicio"][:2]) * 60 + int(window["inicio"][3:]) <= appointment_start
                        and (appointment_start - (int(window["inicio"][:2]) * 60 + int(window["inicio"][3:]))) % step == 0
                        for window in valid_windows
                    )
                )
                blocks = entry.get("bloqueios", [])
                blocked = False
                if isinstance(blocks, list):
                    for block in blocks:
                        if not isinstance(block, dict) or str(block.get("data", "")) != appointment_date:
                            continue
                        block_start, block_end = block.get("inicio"), block.get("fim")
                        if not block_start or not block_end:
                            blocked = True
                            break
                        if not TIME_PATTERN.fullmatch(str(block_start)) or not TIME_PATTERN.fullmatch(str(block_end)):
                            blocked = True
                            break
                        if (
                            int(block_start[:2]) * 60 + int(block_start[3:]) < appointment_end
                            and int(block_end[:2]) * 60 + int(block_end[3:]) > appointment_start
                        ):
                            blocked = True
                            break
                if has_window and aligned and not blocked:
                    fits = True
                    break
            if not fits:
                raise ServiceError(
                    "A alteração na disponibilidade conflita com consulta ativa em "
                    f"{appointment_date} às {start_text}. Preserve esse horário ou resolva o atendimento antes.",
                    409,
                )

    def _next_numeric_id(self, records):
        ids = [
            record.get("id")
            for record in records
            if isinstance(record.get("id"), int)
            and not isinstance(record.get("id"), bool)
        ]
        return max(ids, default=0) + 1

    @staticmethod
    def _parse_id(value):
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if not isinstance(value, str) or not value.strip():
            raise ServiceError("ID inválido", 400)
        value = value.strip()
        if OBJECT_ID_PATTERN.fullmatch(value):
            return value
        if value.isdecimal():
            return int(value)
        # Identificadores estáveis textuais (ex.: registros demonstrativos DEMO-...).
        return value

    @staticmethod
    def _label(collection):
        return {
            "pacientes": "Paciente",
            "medicos": "Médico",
        }.get(collection, "Registro")

    @staticmethod
    def _require_admin(actor):
        if not is_admin(actor):
            raise ServiceError("Acesso não autorizado", 403)

    @staticmethod
    def _setting_owner_id(record):
        owner_id = record.get(
            "usuarioId",
            record.get("usuario_id", record.get("userId")),
        )
        return str(owner_id) if owner_id is not None else None

    @classmethod
    def _authorize_user_setting(cls, record, actor):
        if is_admin(actor):
            return
        if cls._setting_owner_id(record) != str(actor.get("id")):
            raise ServiceError("Acesso não autorizado", 403)
