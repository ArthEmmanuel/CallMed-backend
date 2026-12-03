import unicodedata
from typing import Any


_CANONICAL_GENDERS = {"feminino", "masculino"}


def normalize_gender_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.strip().casefold())
    return "".join(
        character
        for character in normalized
        if not unicodedata.combining(character)
    )


def normalize_professional_gender(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = normalize_gender_text(value)
    return normalized if normalized in _CANONICAL_GENDERS else None


def doctor_professional_gender(doctor: dict[str, Any]) -> str | None:
    return normalize_professional_gender(doctor.get("generoProfissional"))
