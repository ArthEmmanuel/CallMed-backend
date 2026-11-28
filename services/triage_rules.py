import re
import unicodedata


RULES_VERSION = "draft-3"
SOURCES_REVIEWED_ON = "2026-11-27"

SOURCES = {
    "samu_192": "https://www.gov.br/saude/pt-br/composicao/saes/samu-192/samu-192",
    "stroke": "https://www.cdc.gov/stroke/signs-symptoms/index.html",
    "chest_pain": "https://www.nhs.uk/symptoms/chest-pain/",
    "anaphylaxis": "https://www.nhs.uk/conditions/anaphylaxis/",
    "emotional_support": "https://cvv.org.br/",
}

CATEGORY_KEYWORDS = {
    "respiratorio": (
        "falta de ar", "tosse", "chiado", "respirar", "respiracao",
        "congestao", "catarro", "febre", "tossindo", "sem ar",
        "dificuldade para respirar", "dificuldade pra respirar",
    ),
    "digestivo": (
        "dor abdominal", "dor na barriga", "barriga doendo", "barriga doi",
        "estomago doendo", "nausea", "enjoado", "enjoada",
        "vontade de vomitar", "vomito", "diarreia", "prisao de ventre",
        "azia", "estomago", "vesicula", "vesicula biliar",
    ),
    "neurologico": (
        "dor de cabeca", "enxaqueca", "tontura", "formigamento",
        "fraqueza", "visao", "fala", "cabeca doi", "cabeca doendo",
        "cabeca latejando", "latejando na cabeca", "pressao na cabeca",
        "latejando na testa", "testa doendo",
    ),
    "pele": ("pele", "mancha", "coceira", "ferida", "erupcao", "acne"),
    "urinario": (
        "urina", "urinario", "ardor ao urinar", "dor ao urinar",
        "frequencia urinaria",
    ),
    "saude_mental": (
        "ansiedade", "depressao", "angustia", "tristeza", "panico",
        "insonia", "sofrimento emocional", "ansioso", "ansiosa",
    ),
    "saude_da_mulher": (
        "menstruacao", "menstrual", "gravidez", "gestacao", "vaginal",
    ),
    "infantil": ("crianca", "crianca", "bebe", "infantil"),
    "ocular": (
        "olho", "visao", "vista", "ocular", "vista embacada",
        "visao embacada", "enxergar direito",
        "nao consigo enxergar direito", "nao consigo ver direito",
        "coisas borradas", "tudo borrado",
    ),
    "otologico": (
        "ouvido", "audicao", "zumbido", "dor de ouvido", "ouvido doendo",
        "ouvido tampado", "garganta arranhando", "garganta irritada",
        "dor de garganta",
    ),
    "musculoesqueletico": (
        "joelho", "ombro", "costas", "coluna", "articulacao", "musculo",
        "osso", "torcao", "entorse", "dor nas costas", "costas doendo",
        "joelho doendo",
    ),
    "cardiovascular": (
        "palpitacao", "palpitacoes", "coracao batendo rapido",
        "coracao acelerado", "batimentos acelerados", "taquicardia",
    ),
    "fadiga": ("cansaco", "cansado", "cansada", "fadiga", "sem energia"),
    "dor": (
        "dor", "dores", "doendo", "dolorido", "dolorida", "queimacao", "queimando",
        "colica", "colicas",
    ),
}

FOLLOW_UP_FIELDS = {
    "respiratorio": ("duracao", "intensidade", "evolucao", "associados"),
    "digestivo": ("duracao", "intensidade", "evolucao", "associados"),
    "neurologico": ("duracao", "evolucao", "associados"),
    "pele": ("localizacao", "duracao", "associados", "evolucao"),
    "urinario": ("duracao", "associados", "evolucao"),
    "saude_mental": ("duracao", "impacto"),
    "saude_da_mulher": ("duracao", "associados"),
    "infantil": ("duracao", "evolucao", "associados"),
    "ocular": ("duracao", "evolucao", "associados"),
    "otologico": ("duracao", "evolucao", "associados"),
    "musculoesqueletico": (
        "localizacao", "duracao", "circunstancias", "intensidade",
    ),
    "cardiovascular": ("duracao", "associados"),
    "fadiga": ("duracao", "evolucao", "impacto"),
    "dor": ("localizacao", "duracao", "intensidade", "evolucao"),
    "geral": ("duracao", "evolucao", "impacto"),
}

QUESTIONS = {
    "localizacao": "Em que parte do corpo você sente a dor?",
    "frequencia": "Essa dor aparece e passa ou fica o tempo todo?",
    "circunstancias": "Você percebe alguma situação que faz a dor aparecer ou piorar?",
    "duracao": "Faz quanto tempo que você está sentindo isso? Pode ser aproximado.",
    "intensidade": "Como você descreveria a intensidade: leve, moderada ou forte?",
    "evolucao": "Desde que começou, melhorou, piorou ou continua igual?",
    "associados": "Além disso, percebeu outro sintoma? Pode me contar qual.",
    "impacto": "Isso tem atrapalhado alguma atividade do seu dia?",
}

SPECIALTY_RULES = {
    "otologico": ("otorrinolaringologia", "otorrino"),
    "pele": ("dermatologia",),
    "musculoesqueletico": ("ortopedia",),
    "cardiovascular": ("cardiologia", "clinica medica", "clinica geral"),
    "fadiga": ("clinica medica", "clinica geral"),
    "ocular": ("oftalmologia",),
    "digestivo": ("gastroenterologia",),
    "urinario": ("urologia", "clinica medica", "clinica geral"),
    "neurologico": ("neurologia", "clinica medica", "clinica geral"),
    "respiratorio": ("pneumologia", "clinica medica", "clinica geral"),
    "saude_mental": ("psiquiatria",),
    "saude_da_mulher": ("ginecologia",),
    "infantil": ("pediatria",),
    "dor": ("clinica medica", "clinica geral"),
    # A conversa sem um sintoma/categoria identificado não basta para sugerir
    # uma especialidade. A busca tradicional continua disponível nesse caso.
    "geral": (),
}

SPECIALTY_CATEGORY_LABELS = {
    "otologico": "ouvido, nariz ou garganta",
    "pele": "pele",
    "musculoesqueletico": "articulações, músculos ou ossos",
    "cardiovascular": "coração ou circulação",
    "fadiga": "cansaço ou falta de energia",
    "ocular": "olhos ou visão",
    "digestivo": "sistema digestivo",
    "urinario": "sistema urinário",
    "neurologico": "cabeça, equilíbrio ou sensibilidade",
    "respiratorio": "respiração",
    "saude_mental": "saúde emocional",
    "saude_da_mulher": "saúde da mulher",
    "infantil": "saúde infantil",
    "dor": "dor relatada",
}

TYPO_TOLERANT_TERMS = {
    "ansiedade", "barriga", "batendo", "cabeca", "cansaco", "cansado",
    "cansada", "coracao", "costas", "dificuldade", "doendo", "enjoado",
    "enjoada", "embacada", "garganta", "joelho", "latejando", "ouvido",
    "palpitacao", "palpitacoes", "rapido", "respirar", "tossindo", "vista",
    "visao", "vomitar", "queimacao", "arranhando", "estomago", "testa",
    "vesicula", "colica", "febre",
}

COMMON_TYPO_CORRECTIONS = {
    "dueno": "doendo",
    "doeno": "doendo",
    "embassada": "embacada",
    "embassado": "embacado",
    "visucula": "vesicula",
    "visicula": "vesicula",
    "vesicua": "vesicula",
    "aco": "acho",
    "cansaso": "cansaco",
}

CONTEXTUAL_CATEGORY_RULES = {
    "digestivo": (
        ("barriga", "abdomen", "estomago"),
        ("doendo", "doi", "queimando", "queimacao"),
    ),
    "neurologico": (
        ("cabeca", "testa"),
        ("doendo", "doi", "latejando", "pulsando", "explodir", "pressao"),
    ),
    "musculoesqueletico": (
        ("joelho", "ombro", "costas", "coluna", "articulacao", "musculo"),
        ("doendo", "doi", "dolorido", "dolorida"),
    ),
    "otologico": (
        ("ouvido", "garganta"),
        ("doendo", "doi", "arranhando", "irritada", "tampado"),
    ),
    "cardiovascular": (
        ("coracao",),
        ("batendo", "acelerado", "rapido", "palpitando", "palpitacao"),
    ),
}

URGENT_RULES = (
    {
        "id": "chest_pain_with_concerning_symptoms",
        "label": "Dor ou pressão no peito com outros sintomas preocupantes",
        "source": SOURCES["chest_pain"],
        "signals": (
            "dor no peito", "pressao no peito", "aperto no peito",
            "queimacao no peito", "queimando no peito",
        ),
        "associated": (
            "falta de ar", "suor frio", "suando", "suor excessivo",
            "tontura", "desmaio", "nausea", "dor no braco", "dor na mandibula",
        ),
    },
    {
        "id": "sudden_chest_pain",
        "label": "Dor ou desconforto no peito de aparecimento súbito",
        "source": SOURCES["samu_192"],
        "signals": (
            "dor no peito", "pressao no peito", "aperto no peito",
            "queimacao no peito", "queimando no peito",
        ),
        "onset": (
            "de repente", "subitamente", "dor subita", "comecou agora",
            "apareceu agora", "surgiu agora",
        ),
    },
    {
        "id": "severe_breathing_difficulty",
        "label": "Dificuldade intensa para respirar",
        "source": SOURCES["chest_pain"],
        "signals": (
            "nao consigo respirar", "nao consegue respirar",
            "dificuldade intensa para respirar",
            "dificuldade grave para respirar", "falta de ar intensa",
            "falta de ar grave", "estou sufocando",
            "labios azulados", "labios arroxeados",
        ),
    },
    {
        "id": "possible_stroke_signs",
        "label": "Alteração súbita de força, fala, face, visão ou equilíbrio",
        "source": SOURCES["stroke"],
        "signals": (
            "fraqueza de um lado", "fraqueza em um lado",
            "um lado do corpo", "rosto torto", "boca torta",
            "face caída", "fala enrolada", "dificuldade para falar",
            "nao consigo falar", "perda subita da visao",
            "visao subitamente", "perdi o equilibrio de repente",
        ),
        "onset": ("de repente", "subitamente", "agora", "inicio subito"),
    },
    {
        "id": "unconscious_or_seizing",
        "label": "Perda de consciência ou convulsão em curso",
        "source": SOURCES["samu_192"],
        "signals": (
            "nao acorda", "nao consigo acordar", "inconsciente agora",
            "desmaiou agora", "estou desmaiando", "convulsao agora",
            "convulsionando", "crise convulsiva agora",
        ),
    },
    {
        "id": "severe_bleeding",
        "label": "Sangramento intenso ou que não para",
        "source": SOURCES["samu_192"],
        "signals": (
            "sangramento intenso", "sangrando muito", "sangue nao para",
            "nao para de sangrar", "hemorragia intensa",
        ),
    },
    {
        "id": "possible_severe_allergic_reaction",
        "label": "Inchaço súbito na boca ou garganta com dificuldade respiratória",
        "source": SOURCES["anaphylaxis"],
        "signals": (
            "lingua inchada", "garganta inchada", "labios inchados",
            "inchaco na lingua", "inchaco na garganta", "inchaco nos labios",
        ),
        "associated": (
            "falta de ar", "dificuldade para respirar",
            "dificuldade para engolir", "nao consigo engolir",
        ),
    },
    {
        "id": "immediate_self_harm_risk",
        "label": "Risco imediato de ferir a si ou outra pessoa",
        "source": SOURCES["samu_192"],
        "signals": (
            "vou me matar", "vou tirar minha vida", "vou me ferir agora",
            "plano para me matar", "vou machucar alguem agora",
            "risco de machucar alguem agora",
        ),
    },
)

URGENT_RESPONSE = (
    "O que você descreveu pode precisar de atendimento imediato. Esta conversa "
    "não consegue avaliar a gravidade nem substituir um profissional. "
    "Interrompa a triagem e procure um serviço de emergência agora ou ligue "
    "192 (SAMU) no Brasil. Não espere uma consulta ou resposta pelo aplicativo."
)

SAFETY_SCREEN_QUESTION = (
    "Além dessa queixa, há algum sinal grave acontecendo agora? Pode me contar "
    "com suas palavras."
)

UNCERTAINTY_PHRASES = (
    "acho que sim",
    "acho que nao",
    "acredito que sim",
    "acredito que nao",
    "talvez nao",
    "talvez",
    "mais ou menos",
    "nao tenho certeza",
    "nao sei",
    "um pouco",
    "pode ser",
    "nao muito",
)


def classify_reply(value):
    """Classify a natural-language reply without treating uncertainty as yes."""
    normalized = normalize_symptom_text(value)
    if any(_phrase_occurs(normalized, phrase) for phrase in UNCERTAINTY_PHRASES):
        return "uncertain"
    if normalized in {"sim", "s", "yes", "tenho", "estou"} or normalized.startswith(
        ("sim ", "tenho ", "estou ")
    ):
        return "affirmative"
    if normalized in {"nao", "n", "no", "nenhum", "nenhuma", "nada"} or normalized.startswith(
        ("nao ", "nenhum ", "nenhuma ", "nada ")
    ):
        return "negative"
    return "free_text"


def normalize_text(value):
    normalized = unicodedata.normalize("NFD", str(value).casefold())
    normalized = "".join(
        char for char in normalized if unicodedata.category(char) != "Mn"
    )
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", normalized)).strip()


def _edit_distance(left, right):
    previous = list(range(len(right) + 1))
    for left_index, left_char in enumerate(left, start=1):
        current = [left_index]
        for right_index, right_char in enumerate(right, start=1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[right_index] + 1,
                    previous[right_index - 1] + (left_char != right_char),
                )
            )
        previous = current
    return previous[-1]


def normalize_symptom_text(value):
    """Normalize likely typos for matching without changing stored messages."""
    normalized = normalize_text(value)
    result = []
    for token in normalized.split():
        token = re.sub(r"(.)\1{2,}", r"\1", token)
        correction = COMMON_TYPO_CORRECTIONS.get(token)
        if correction is None and len(token) >= 5:
            candidates = [
                term
                for term in TYPO_TOLERANT_TERMS
                if abs(len(term) - len(token)) <= 1
                and _edit_distance(token, term) <= 1
            ]
            if len(candidates) == 1:
                correction = candidates[0]
        result.append(correction or token)
    return " ".join(result)


def _phrase_occurs(text, phrase):
    normalized = normalize_symptom_text(text)
    target = normalize_symptom_text(phrase)
    for match in re.finditer(rf"(?<!\w){re.escape(target)}(?!\w)", normalized):
        prefix = normalized[max(0, match.start() - 70):match.start()]
        if re.search(r"\b(?:nao|sem|nunca|nega|negou)\b(?:\W+\w+){0,4}\W*$", prefix):
            continue
        return True
    return False


def _has_contextual_symptom(text, anchors, manifestations):
    tokens = normalize_symptom_text(text).split()
    negation_words = {"nao", "sem", "nunca", "nega", "negou"}
    for anchor_index, anchor in enumerate(tokens):
        if anchor not in anchors:
            continue
        prefix = tokens[max(0, anchor_index - 4):anchor_index]
        if any(word in negation_words for word in prefix):
            continue
        for index in range(anchor_index + 1, min(len(tokens), anchor_index + 6)):
            if tokens[index] in negation_words:
                break
            if tokens[index] in manifestations:
                return True
    return False


def detect_urgent_signals(text):
    alerts = []
    for rule in URGENT_RULES:
        signal_present = any(
            _phrase_occurs(text, signal) for signal in rule["signals"]
        )
        if not signal_present:
            continue
        associated = rule.get("associated")
        if associated and not any(
            _phrase_occurs(text, signal) for signal in associated
        ):
            continue
        onset = rule.get("onset")
        if onset and not any(_phrase_occurs(text, signal) for signal in onset):
            continue
        alerts.append(
            {
                "codigo": rule["id"],
                "sinal": rule["label"],
                "fonte": rule["source"],
            }
        )
    return alerts


def classify_categories(text):
    normalized = normalize_symptom_text(text)
    categories = []
    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(
            _phrase_occurs(normalized, keyword)
            for keyword in keywords
        ):
            categories.append(category)
    for category, (anchors, manifestations) in CONTEXTUAL_CATEGORY_RULES.items():
        if category not in categories and _has_contextual_symptom(
            normalized, anchors, manifestations
        ):
            categories.append(category)
    return categories or ["geral"]


def infer_fields(text):
    normalized = normalize_symptom_text(text)
    fields = {}

    duration_patterns = (
        r"\b(?:ha|faz)\s+.{1,35}?\b(?:segundo|segundos|minuto|minutos|hora|horas|dia|dias|semana|semanas|mes|meses|ano|anos)\b",
        r"\b(?:desde ontem|desde hoje|desde esta manha|desde a semana passada)\b",
        r"\b(?:desde|faz|ha|tem)\s+(?:uns?\s+)?(?:\d+\s+)?(?:segundos?|minutos?|horas?|dias?|semanas?|meses?|anos?)\b",
        r"\buns?\s+(?:poucos?\s+)?(?:dias?|semanas?|meses?)\b",
    )
    for pattern in duration_patterns:
        match = re.search(pattern, normalized)
        if match:
            fields["duracao"] = match.group(0)
            break

    for value, phrases in {
        "intermitente": (
            "de vez em quando", "as vezes", "vai e volta", "vem e volta",
            "aparece e desaparece", "comeca e depois passa",
        ),
        "diaria": ("todo dia", "todos os dias", "diariamente"),
        "semanal": ("toda semana", "todas as semanas", "semanalmente"),
        "constante": ("o tempo todo", "sem parar", "constantemente"),
    }.items():
        if any(_phrase_occurs(normalized, phrase) for phrase in phrases):
            fields["frequencia"] = value
            break

    intensity = re.search(
        r"\b(?:nota|intensidade)\s*(?:de)?\s*(10|[0-9])"
        r"(?:\s*(?:de|/)\s*10)?\b",
        normalized,
    )
    if intensity:
        fields["intensidade"] = intensity.group(1) + "/10"
    else:
        for value in (
            "leve", "moderada", "moderado", "intensa", "intenso", "forte", "fortes"
        ):
            if _phrase_occurs(normalized, value):
                fields["intensidade"] = value
                break

    for value, phrases in {
        "melhorando": (
            "esta melhorando", "melhorando", "melhorou", "esta passando",
        ),
        "piorando": (
            "esta piorando", "piorando", "piorou", "ficou mais forte",
        ),
        "estavel": ("continua igual", "esta igual", "sem mudanca"),
    }.items():
        if any(_phrase_occurs(normalized, phrase) for phrase in phrases):
            fields["evolucao"] = value
            break

    location_terms = (
        "cabeca", "peito", "barriga", "abdomen", "ouvido", "garganta",
        "nariz", "olho", "visao", "vista", "testa", "costas", "coluna",
        "joelho", "ombro", "braco", "perna", "mao", "pe", "pele", "vesicula",
        "articulacao", "coracao", "estomago", "vesicula",
    )
    locations = [
        term for term in location_terms
        if _phrase_occurs(normalized, term)
    ]
    if locations:
        fields["localizacao"] = locations

    for phrase in (
        "ao caminhar",
        "quando caminho",
        "quando ando",
        "ao andar",
        "quando me movimento",
        "ao me movimentar",
        "durante atividade",
    ):
        if _phrase_occurs(normalized, phrase):
            fields["circunstancias"] = phrase
            break

    body_locations = {
        "abdomen", "braco", "barriga", "cabeca", "coluna", "garganta", "vesicula",
        "joelho", "mao", "nariz", "olho", "ombro", "ouvido", "pe",
        "pele", "perna", "peito",
    }
    occurrences = []
    for keywords in CATEGORY_KEYWORDS.values():
        for keyword in keywords:
            match = re.search(
                rf"(?<!\w){re.escape(normalize_symptom_text(keyword))}(?!\w)",
                normalized,
            )
            if match:
                occurrences.append(
                    (
                        match.start(),
                        match.end(),
                        normalize_text(keyword),
                    )
                )
    occurrences.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    non_overlapping = []
    for occurrence in occurrences:
        if non_overlapping and occurrence[0] < non_overlapping[-1][1]:
            continue
        non_overlapping.append(occurrence)
    primary_term = next(
        (term for _, _, term in non_overlapping if term not in body_locations),
        None,
    )
    associated = {
        term
        for _, _, term in non_overlapping
        if term not in body_locations and term != primary_term
    }
    if associated:
        fields["sintomas_associados"] = sorted(associated)

    return fields


def suggest_registered_specialties(categories, catalog, doctors):
    del doctors  # Specialties must come from the maintained catalog.
    registered = []
    registered_records = []
    for record in catalog:
        if normalize_text(record.get("status", "ativo")) != "ativo":
            continue
        name = (
            record.get("nome")
            or record.get("name")
            or record.get("especialidade")
        )
        if isinstance(name, str) and name.strip():
            registered.append(name.strip())
            registered_records.append(record)

    unique_registered = []
    registered_keys = set()
    for name in registered:
        key = _normalize_specialty_name(name)
        if key and key not in registered_keys:
            registered_keys.add(key)
            unique_registered.append(name)
    suggestions = []
    matched_categories = {}
    for category in categories:
        aliases = SPECIALTY_RULES.get(category, ())
        for registered_name in unique_registered:
            normalized_name = _normalize_specialty_name(registered_name)
            if any(
                normalized_name == _normalize_specialty_name(alias)
                for alias in aliases
            ):
                if registered_name not in suggestions:
                    suggestions.append(registered_name)
                matched_categories.setdefault(registered_name, []).append(category)

    explanations = []
    for name in suggestions:
        matched = list(dict.fromkeys(matched_categories.get(name, [])))
        labels = [
            SPECIALTY_CATEGORY_LABELS[category]
            for category in matched
            if category in SPECIALTY_CATEGORY_LABELS
        ]
        explanations.append(
            {
                "especialidade": name,
                "categorias": matched,
                "justificativa": (
                    "O relato menciona "
                    + ", ".join(labels)
                    + ". Essa especialidade pode avaliar queixas dessa área; "
                    "a associação é preliminar e não é um diagnóstico."
                ),
            }
        )

    return {
        "sugeridas_preliminarmente": suggestions,
        "sugeridas_com_id": [
            {
                "id": record.get("id"),
                "nome": next(
                    (
                        name
                        for name in suggestions
                        if _normalize_specialty_name(name)
                        == _normalize_specialty_name(
                            record.get("nome")
                            or record.get("name")
                            or record.get("especialidade")
                            or ""
                        )
                    ),
                    None,
                ),
            }
            for record in registered_records
            if record.get("id") is not None
            and any(
                _normalize_specialty_name(
                    record.get("nome")
                    or record.get("name")
                    or record.get("especialidade")
                    or ""
                )
                == _normalize_specialty_name(name)
                for name in suggestions
            )
        ],
        "justificativas": explanations,
        "cadastradas_no_sistema": unique_registered,
        "regra": RULES_VERSION,
        "estado_validacao_clinica": "requer_revisao_profissional",
        "fontes_oficiais_consultadas_em": SOURCES_REVIEWED_ON,
    }


def _normalize_specialty_name(value):
    normalized = unicodedata.normalize("NFKD", str(value or "").casefold())
    return "".join(
        character
        for character in normalized
        if not unicodedata.combining(character)
    ).strip()
