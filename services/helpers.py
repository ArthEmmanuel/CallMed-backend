from services.authorization import user_role


def as_id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def normalize_text(value):
    if value is None:
        return ""
    return str(value).strip().lower()


def deduplicate_demo_doctors(doctors):
    """Collapse repeated rows by persisted ID; hide only suspicious records.

    Profissionais explicitamente marcados como demonstrativos
    (``isDemo``/``is_demo``/``origem="demo"``/``dataOrigin="demo"``) permanecem
    visíveis: são dados fictícios transparentes, não registros reais. Registros
    que apenas *parecem* demo (CRM/nome/e-mail de exemplo) sem marcação
    explícita são ocultados. Duplicatas por ID são unificadas.
    """
    result = []
    by_id = {}
    for doctor in doctors:
        if not isinstance(doctor, dict) or is_hidden_professional(doctor):
            continue
        record_id = doctor.get("id")
        if record_id is None:
            continue
        key = str(as_id(record_id))
        if key not in by_id:
            by_id[key] = dict(doctor)
            result.append(by_id[key])
            continue

        existing = by_id[key]
        for field in ("especialidades", "clinicas", "clinicaIds", "especialidadeIds"):
            values = []
            for value in (existing.get(field), doctor.get(field)):
                values.extend(value if isinstance(value, list) else [value] if value else [])
            if values:
                unique = []
                seen = set()
                for value in values:
                    marker = str(value.get("id", value.get("nome", value))) if isinstance(value, dict) else str(value)
                    if marker not in seen:
                        seen.add(marker)
                        unique.append(value)
                existing[field] = unique
    return result


def is_demo_professional(doctor):
    """Retorna True se o registro for (ou parecer) demonstrativo/fictício.

    Usado para transparência e para NUNCA tratar demo como verificado. Não
    implica ocultar da busca: veja :func:`is_explicitly_demo` e
    :func:`is_hidden_professional`.
    """
    if not isinstance(doctor, dict):
        return True
    if is_explicitly_demo(doctor):
        return True
    markers = (
        doctor.get("crm"),
        doctor.get("nome"),
        doctor.get("email"),
        doctor.get("origem"),
    )
    normalized = [str(value or "").strip().casefold() for value in markers]
    return any(
        value.startswith("demo-")
        or "crm demo" in value
        or "demo-crm" in value
        or "exemplo" in value
        or value.endswith("@example.com")
        or value.endswith("@example.test")
        or value == "demo"
        for value in normalized
    )


def is_explicitly_demo(doctor):
    """Marcação explícita de registro fictício criado pelo seed demonstrativo."""
    if not isinstance(doctor, dict):
        return False
    if (
        doctor.get("isDemo") is True
        or doctor.get("is_demo") is True
        or doctor.get("demo") is True
        or doctor.get("perfilDemonstrativo") is True
    ):
        return True
    origem = str(doctor.get("origem") or "").strip().casefold()
    data_origin = str(doctor.get("dataOrigin") or "").strip().casefold()
    if origem == "demo" or data_origin == "demo":
        return True
    if doctor.get("demoCode") or doctor.get("demo_code"):
        return True
    return False


def is_hidden_professional(doctor):
    """Registro ocultado da busca/matchmaking.

    Perfis explicitamente demonstrativos e perfis legados claramente marcados
    pelo CRM/e-mail demonstrativo permanecem visíveis e são identificados pela
    transparência da resposta. Registros genéricos sem esse contexto continuam
    ocultos quando parecem exemplos.
    """
    if not isinstance(doctor, dict):
        return True
    if is_explicitly_demo(doctor):
        return False
    crm = str(doctor.get("crm") or "").strip().casefold()
    email = str(doctor.get("email") or "").strip().casefold()
    if crm.startswith("demo-") or email.endswith("@demo.callmed.test"):
        return False
    return is_demo_professional(doctor)


def owns_profile(profile, actor):
    profile_user_id = profile.get("usuarioId")
    if profile_user_id is not None:
        return str(profile_user_id) == str(actor.get("id"))

    profile_email = str(profile.get("email") or "").strip()
    actor_email = str(actor.get("email") or "").strip()
    if profile_email and actor_email:
        return profile_email.casefold() == actor_email.casefold()

    # Profile IDs belong to their own collections. Never treat one as a user ID.
    return False


def sanitize_user(user):
    if user is None:
        return None
    response = dict(user)
    for field in ("senha", "password", "passwordHash", "_id", "token"):
        response.pop(field, None)
    if (
        str(response.get("tipo", "")).casefold() == "admin"
        or str(response.get("tipoClinica", "")).casefold() == "admin"
    ):
        response["tipo"] = "admin"
    role = user_role(response)
    if role in {"admin", "medico", "paciente"}:
        response["papel"] = role
    return response


def normalize_profile_payload(payload):
    if not isinstance(payload, dict):
        return {}

    normalized = {}
    allowed_keys = {
        "nome",
        "email",
        "senha",
        "telefone",
        "tipo",
        "dataNascimento",
        "data_nascimento",
        "birthDate",
    }
    for key, value in payload.items():
        if key in allowed_keys:
            normalized[key] = value

    aliases = {
        "name": "nome",
        "Email": "email",
        "password": "senha",
        "phone": "telefone",
    }
    for alias, canonical in aliases.items():
        if canonical not in normalized and alias in payload:
            normalized[canonical] = payload[alias]

    if "tipo" not in normalized:
        for alias in ("type", "tipoUsuario", "userType"):
            if alias in payload:
                normalized["tipo"] = payload[alias]
                break

    if "dataNascimento" not in normalized:
        for alias in ("data_nascimento", "birthDate", "birthdate"):
            if alias in payload:
                normalized["dataNascimento"] = payload[alias]
                break

    return normalized


def merge_profile(user, paciente=None):
    base = sanitize_user(user) or {}
    profile = dict(base)

    if paciente:
        profile.update(
            {
                "id": paciente.get("id", user.get("id") if user else None),
                "usuarioId": user.get("id") if user else paciente.get("usuarioId"),
                "telefone": paciente.get("telefone") or profile.get("telefone"),
                "dataNascimento": (
                    paciente.get("dataNascimento")
                    or paciente.get("data_nascimento")
                    or profile.get("dataNascimento")
                ),
                "data_nascimento": (
                    paciente.get("data_nascimento")
                    or paciente.get("dataNascimento")
                    or profile.get("data_nascimento")
                ),
                "status": paciente.get("status") or profile.get("status"),
            }
        )

    if "telefone" not in profile and user and "telefone" in user:
        profile["telefone"] = user.get("telefone")
    return profile


def normalize_appointment(appointment):
    item = dict(appointment)
    for internal_field in ("slotLocks", "slotKey", "slotAtivo"):
        item.pop(internal_field, None)
    aliases = {
        "pacienteId": "paciente_id",
        "medicoId": "medico_id",
        "pacienteNome": "paciente_nome",
        "pacienteTelefone": "paciente_telefone",
        "medicoNome": "medico_nome",
        "medicoEspecialidade": "medico_especialidade",
        "triagemId": "triagem_id",
    }
    for camel_key, snake_key in aliases.items():
        if camel_key not in item and snake_key in item:
            item[camel_key] = item[snake_key]
        if snake_key not in item and camel_key in item:
            item[snake_key] = item[camel_key]
    return item
