import unicodedata


def _normalized_role(value):
    value = unicodedata.normalize("NFKD", str(value or "").strip().casefold())
    return "".join(
        character for character in value if not unicodedata.combining(character)
    )


def is_admin(user):
    return bool(user) and (
        _normalized_role(user.get("tipoClinica")) == "admin"
        or _normalized_role(user.get("tipo")) == "admin"
    )


def user_role(user):
    if is_admin(user):
        return "admin"

    role = _normalized_role(user.get("tipo"))
    clinic_role = _normalized_role(user.get("tipoClinica"))
    if role == "paciente":
        return "paciente"
    if role == "medico" or clinic_role == "medico":
        return "medico"
    return None
