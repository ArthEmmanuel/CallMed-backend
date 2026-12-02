"""Canonicalização das modalidades de atendimento CallMed.

Fonte única de verdade para a modalidade de atendimento em todas as camadas
(banco, modelos, API, serviços, matchmaking e agendamento).

Valores canônicos (maiúsculos, idênticos em todo o sistema):

- ``PRESENCIAL``: atendimento físico em clínica, consultório ou estabelecimento.
- ``ONLINE``: atendimento remoto (teleconsulta).

Compatibilidade: valores legados/aliases são normalizados explicitamente para os
valores canônicos. Não existe divergência silenciosa entre ``online``/``ONLINE``,
``virtual``/``remoto``/``teleconsulta`` ou ``presencial``/``PRESENCIAL``.
"""

from __future__ import annotations

import unicodedata
from typing import Any

from services.errors import ServiceError

PRESENCIAL = "PRESENCIAL"
ONLINE = "ONLINE"

#: Modalidades válidas (canônicas).
MODALIDADES: tuple[str, str] = (PRESENCIAL, ONLINE)

#: Modalidade usada quando um cadastro legado não informa nenhuma modalidade.
#: Profissionais antigos eram, por padrão, atendidos presencialmente.
DEFAULT_MODALIDADE = PRESENCIAL

#: Valores aceitos como "sem filtro" (todas as modalidades).
ALL_MODALITIES_TOKENS = {"", "todas", "todos", "all", "any", "qualquer", "todas as modalidades", "sem preferencia", "sem preferência", "sem_preferencia", "qualquer modalidade", "indiferente", "nao sei", "não sei", "todas as opções"}

_ALIAS_MAP: dict[str, str] = {}


def _register(canonical: str, aliases: list[str]) -> None:
    for alias in aliases:
        _ALIAS_MAP[_fold(alias)] = canonical


def _fold(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").strip().casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    # colapsa separadores (espaço, hífen, underscore) para casar variações.
    out = []
    previous_sep = False
    for ch in text:
        if ch in {" ", "-", "_", "/", "."}:
            if out and not previous_sep:
                out.append(" ")
            previous_sep = True
        else:
            out.append(ch)
            previous_sep = False
    return "".join(out).strip()


_register(
    PRESENCIAL,
    [
        "PRESENCIAL",
        "presencial",
        "Presencial",
        "in person",
        "in-person",
        "inperson",
        "in_person",
        "fisico",
        "físico",
        "fisica",
        "física",
        "local",
        "clinica",
        "clínica",
        "consultorio",
        "consultório",
        "presencialmente",
        "atendimento presencial",
        "presential",
        "f2f",
        "nao online",
        "não online",
        "nao remoto",
        "não remoto",
    ],
)
_register(
    ONLINE,
    [
        "ONLINE",
        "online",
        "Online",
        "on-line",
        "remoto",
        "remota",
        "remote",
        "virtual",
        "teleconsulta",
        "tele consulta",
        "telemedicina",
        "telemedicine",
        "a distancia",
        "à distância",
        "a_distancia",
        "digital",
        "atendimento online",
        "atendimento remoto",
        "consulta online",
        "consulta remota",
        "teleatendimento",
    ],
)


def normalize_modality(value: Any) -> str | None:
    """Retorna ``PRESENCIAL``/``ONLINE`` ou ``None`` se não reconhecido."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, dict):
        return normalize_modality(
            value.get("modalidade")
            or value.get("value")
            or value.get("nome")
            or value.get("name")
        )
    return _ALIAS_MAP.get(_fold(value))


def is_valid_modality(value: Any) -> bool:
    return normalize_modality(value) is not None


def normalize_modalities(value: Any, *, strict: bool = False) -> list[str]:
    """Normaliza uma lista/string de modalidades para a lista canônica única."""
    if value is None:
        return []
    if isinstance(value, str):
        # uma string pode conter várias modalidades separadas por vírgula
        raw_items: list[Any] = [part for part in value.replace(";", ",").split(",")]
    elif isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        raw_items = [value]

    result: list[str] = []
    unknown: list[str] = []
    for item in raw_items:
        canonical = normalize_modality(item)
        if canonical is None:
            if str(item or "").strip():
                unknown.append(str(item))
            continue
        if canonical not in result:
            result.append(canonical)
    if strict and unknown:
        raise ServiceError(
            "Modalidade inválida: " + ", ".join(sorted(set(unknown)))
            + ". Use PRESENCIAL ou ONLINE.",
            400,
        )
    # ordem canônica estável: PRESENCIAL antes de ONLINE
    result.sort(key=lambda m: MODALIDADES.index(m))
    return result


def normalize_modality_filter(value: Any) -> str | None:
    """Filtro de busca: ``None`` = todas; senão ``PRESENCIAL``/``ONLINE``."""
    if value is None:
        return None
    if isinstance(value, str) and _fold(value) in ALL_MODALITIES_TOKENS:
        return None
    canonical = normalize_modality(value)
    if canonical is None:
        raise ServiceError(
            "Modalidade inválida. Use PRESENCIAL, ONLINE ou todas.",
            400,
        )
    return canonical


def doctor_modalities(doctor: dict[str, Any]) -> list[str]:
    """Modalidades canônicas oferecidas por um profissional.

    Lê ``modalidades`` (lista canônica) e o alias legado ``modalidade``.
    Cadastros sem modalidade explícita são tratados como presenciais
    (comportamento histórico), sem inventar atendimento online.
    """
    if not isinstance(doctor, dict):
        return [DEFAULT_MODALIDADE]
    collected: list[Any] = []
    for field in ("modalidades", "modalidade"):
        value = doctor.get(field)
        if isinstance(value, list):
            collected.extend(value)
        elif value not in (None, ""):
            collected.append(value)
    normalized = normalize_modalities(collected)
    if normalized:
        return normalized
    return [DEFAULT_MODALIDADE]


def doctor_offers(doctor: dict[str, Any], modality: Any) -> bool:
    """Verifica se o profissional oferece a modalidade (canônica ou alias)."""
    canonical = normalize_modality(modality)
    if canonical is None:
        return False
    return canonical in doctor_modalities(doctor)


def modality_label(value: Any) -> str:
    canonical = normalize_modality(value)
    if canonical == ONLINE:
        return "Online"
    if canonical == PRESENCIAL:
        return "Presencial"
    return str(value or "").strip() or "Não informada"
