"""Base demonstrativa rica e coerente do CallMed (dados 100% fictícios).

Gera registros persistidos, estáveis e idempotentes para desenvolvimento,
testes, demonstrações e validação de busca/matchmaking/agendamento.

Garantias (regra de transparência, seções 5–9 do MEGA PROMPT):

- Todo registro é marcado ``is_demo=true`` + ``isDemo=true`` + ``origem="demo"``
  + ``dataOrigin="demo"`` + ``demoCode`` estável + ``perfilDemonstrativo=true``.
- ``crmValidado=false`` + ``verificado=false``; CRM fictício inválido
  (``DEMO-REG-XXXX``); nenhum CPF/CNPJ/CRM real; nenhum telefone pessoal;
  e-mails ``@demo.callmed.test``; endereços demonstrativos sem unidade real;
  avatares com iniciais (sem foto de pessoa real); avaliações fictícias
  marcadas; não se declara verificação profissional.
- Dados reais nunca são sobrescritos; usuários/agendamentos reais preservados.
- Disponibilidades futuras não sobrepõem a mesma agenda; nada no passado.

Distribuição de modalidades (PRESENCIAL/ONLINE canônicos):
- somente presencial; somente online; ambos. Ver ``MODALITY_PLAN``.

Quantidades-alvo (base atual não possui nada → cria o que falta):
- ≥30 profissionais; ≥10 clínicas; ≥12 especialidades;
- ≥45 grades de disponibilidade; ≥25 combinações profissional-clínica;
- ≥60 disponibilidades futuras.
"""

from __future__ import annotations

from datetime import date, timedelta

from services.modality import ONLINE, PRESENCIAL

DEMO_SCOPE = "callmed-demo-dataset-v2"
SEED_VERSION = 2
ORIGIN_DEMO = "demo"

DEMO_COLLECTIONS = (
    "especialidades",
    "clinicas",
    "medicos",
    "disponibilidades",
    "agendamentos",
    "notificacoes",
)

# --------------------------------------------------------------------------
# Catálogo de especialidades (compatível com o escopo CallMed; ≥12).
# --------------------------------------------------------------------------
SPECIALTIES = [
    ("CLÍNICA GERAL", "Clínica médica / medicina de família"),
    ("CLINICA_MEDICA", "Clínica médica"),
    ("MEDICINA_FAMILIA", "Medicina de família e comunidade"),
    ("CARDIOLOGIA", "Cardiologia"),
    ("DERMATOLOGIA", "Dermatologia"),
    ("PEDIATRIA", "Pediatria"),
    ("GINECOLOGIA", "Ginecologia e obstetrícia"),
    ("OBSTETRICIA", "Obstetrícia"),
    ("ORTOPEDIA", "Ortopedia e traumatologia"),
    ("NEUROLOGIA", "Neurologia"),
    ("PSIQUIATRIA", "Psiquiatria"),
    ("ENDOCRINOLOGIA", "Endocrinologia"),
    ("OFTALMOLOGIA", "Oftalmologia"),
    ("GASTROENTEROLOGIA", "Gastroenterologia"),
    ("UROLOGIA", "Urologia"),
    ("OTORRINOLARINGOLOGIA", "Otorrinolaringologia"),
]

SPECIALTY_NAMES = {
    "CLÍNICA GERAL": "Clínica Geral",
    "CLINICA_MEDICA": "Clínica Médica",
    "MEDICINA_FAMILIA": "Medicina de Família",
    "CARDIOLOGIA": "Cardiologia",
    "DERMATOLOGIA": "Dermatologia",
    "PEDIATRIA": "Pediatria",
    "GINECOLOGIA": "Ginecologia",
    "OBSTETRICIA": "Obstetrícia",
    "ORTOPEDIA": "Ortopedia",
    "NEUROLOGIA": "Neurologia",
    "PSIQUIATRIA": "Psiquiatria",
    "ENDOCRINOLOGIA": "Endocrinologia",
    "OFTALMOLOGIA": "Oftalmologia",
    "GASTROENTEROLOGIA": "Gastroenterologia",
    "UROLOGIA": "Urologia",
    "OTORRINOLARINGOLOGIA": "Otorrinolaringologia",
}

# Pernambuco (escopo territorial atual). Sem coordenadas "precisas verificadas";
# localização só cidade/bairro demonstrativos; sem unidade real.
CITIES = [
    ("Recife", ["Boa Viagem", "Centro", "Pina", "Graças", "Casa Forte", "Espinheiro"]),
    ("Olinda", ["Centro", "Rio Doce", "Peixinhos"]),
    ("Jaboatão dos Guararapes", ["Candeias", "Prazeres", "Jardim Jordão"]),
    ("Paulista", ["Janga", "Arthur Lundgren", "Nobre"]),
    ("Camaragibe", ["Timbi", "Centro", "Vila da Fábrica"]),
    ("São Lourenço da Mata", ["Torre", "Centro", "Nova Esperança"]),
]

CLINIC_SERVICES = [
    "Consultas", "Retorno", "Teleconsulta", "Exames de imagem",
    "Coleta laboratorial", "Vacinação", "Centro cirúrgico dia",
]

CLINIC_NAMES = [
    "Clínica Horizonte Demo",
    "Clínica Primavera Demo",
    "Unidade Aurora Demo",
    "Centro Médico Boreal Demo",
    "Clínica Coral Saúde Demo",
    "Hospital Dia Maré Demo",
    "Centro Especializado Coral Demo",
    "Clínica Família Demo",
    "Unidade Ortopédica Demo",
    "Centro Neurológico Demo",
    "Clínica Cardio Demo",
    "Unidade Pediátrica Demo",
]

# Plano de modalidades: 30 profissionais → 10 só presencial, 8 só online, 12 ambos.
def _modality_for_index(index: int) -> list[str]:
    n = index + 1
    if n <= 10:
        return [PRESENCIAL]
    if n <= 18:
        return [ONLINE]
    return [PRESENCIAL, ONLINE]


FEMALE_NAMES = [
    "Ana", "Beatriz", "Camila", "Daniela", "Elisa", "Fernanda", "Gabriela",
    "Helena", "Isabela", "Júlia", "Larissa", "Mariana", "Natália", "Paula",
    "Renata", "Sofia", "Tatiana", "Vanessa",
]
MALE_NAMES = [
    "André", "Bruno", "Carlos", "Diego", "Eduardo", "Fábio", "Gustavo",
    "Henrique", "Igor", "João", "Leonardo", "Marcos", "Nicolas", "Paulo",
    "Rafael", "Sérgio", "Thiago", "Vitor",
]
SURNAMES = [
    "Silva", "Santos", "Oliveira", "Souza", "Lima", "Pereira", "Costa",
    "Rodrigues", "Almeida", "Fernandes", "Carvalho", "Gomes", "Martins",
    "Araújo", "Ribeiro", "Cardoso", "Teixeira", "Moreira",
]

INSURANCE_PLANS = ["Particular", "Unimed", "Amil", "Bradesco Saúde", "SulAmérica", "NotreDame"]
LANGUAGES = ["Português", "Inglês", "Espanhol", "Libras"]

# Especialidade principal por índice (rotaciona o catálogo; variedade).
def _primary_specialty(index: int) -> str:
    keys = [k for k, _ in SPECIALTIES if k != "CLÍNICA GERAL"]
    return SPECIALTY_NAMES[keys[index % len(keys)]]


def _city_neighborhood(index: int) -> tuple[str, str]:
    city, neighborhoods = CITIES[index % len(CITIES)]
    return city, neighborhoods[(index // len(CITIES)) % len(neighborhoods)]


def _fmt_brl(cents: int) -> float:
    return round(cents / 100, 2)


def _stamp(code: str, record: dict, origem_extra: str = "") -> dict:
    return {
        **record,
        "is_demo": True,
        "isDemo": True,
        "origem": ORIGIN_DEMO,
        "dataOrigin": ORIGIN_DEMO,
        "perfilDemonstrativo": True,
        "demoCode": code,
        "demo_code": code,
        "demoScope": DEMO_SCOPE,
        "seedVersion": SEED_VERSION,
        "verificado": False,
    }


def build_demo_dataset(today: date | None = None) -> dict[str, list[dict]]:
    """Constrói o dataset fictício completo, determinístico e sem efeitos."""
    reference = today or date.today()
    fixtures: dict[str, list[dict]] = {name: [] for name in DEMO_COLLECTIONS}

    # ---- Especialidades (12+) ----
    for index, (key, desc) in enumerate(SPECIALTIES):
        name = SPECIALTY_NAMES.get(key, key.title())
        code = f"DEMO-ESP-{index + 1:03d}"
        fixtures["especialidades"].append(
            _stamp(code, {
                "id": f"demo-esp-{index + 1:03d}",
                "nome": name,
                "name": name,
                "descricao": desc + " (catálogo demonstrativo CallMed).",
                "status": "ativo",
            })
        )
    specialty_catalog_names = [SPECIALTY_NAMES.get(k, k.title()) for k, _ in SPECIALTIES]

    # ---- Clínicas (10+) ----
    clinic_ids: list[str] = []
    for index in range(10):
        clinic_id = f"demo-clinica-{index + 1:03d}"
        clinic_ids.append(clinic_id)
        city, neighborhood = CITIES[index % len(CITIES)], CITIES[index % len(CITIES)][1][0]
        city_name, neigh = CITIES[index % len(CITIES)][0], CITIES[index % len(CITIES)][1][index % len(CITIES[index % len(CITIES)][1])]
        clinic_specs = [specialty_catalog_names[(index + j) % len(specialty_catalog_names)] for j in range(3 + (index % 3))]
        mods = [PRESENCIAL] + ([ONLINE] if index % 2 == 0 else [])
        fixtures["clinicas"].append(
            _stamp(f"DEMO-CLI-{index + 1:03d}", {
                "id": clinic_id,
                "nome": CLINIC_NAMES[index % len(CLINIC_NAMES)],
                "name": CLINIC_NAMES[index % len(CLINIC_NAMES)],
                "descricao": (
                    f"Unidade demonstrativa CallMed em {city_name}/{neigh}. "
                    "Estrutura fictícia; sem endereço de estabelecimento real."
                ),
                "cidade": city_name,
                "bairro": neigh,
                "endereco": f"Endereço demonstrativo (não verificado), {city_name} - {neigh}",
                "localizacao": f"{neigh}, {city_name}",
                "estado": "PE",
                "telefone": "(00) 0000-0000",
                "email": f"clinica.qa{index + 1}@demo.callmed.test",
                "especialidades": clinic_specs,
                "modalidades": mods,
                "modalidade": mods,
                "servicos": CLINIC_SERVICES[:4 + (index % 3)],
                "horarios": {
                    "segunda": [{"inicio": "08:00", "fim": "18:00"}],
                    "terca": [{"inicio": "08:00", "fim": "18:00"}],
                    "quarta": [{"inicio": "08:00", "fim": "18:00"}],
                    "quinta": [{"inicio": "08:00", "fim": "18:00"}],
                    "sexta": [{"inicio": "08:00", "fim": "17:00"}],
                    **({"sabado": [{"inicio": "08:00", "fim": "12:00"}]} if index % 3 == 0 else {}),
                },
                "horariosFuncionamento": "Seg-Sex 08:00-18:00" + ("; Sáb 08:00-12:00" if index % 3 == 0 else ""),
                "status": "ativo",
            })
        )

    # ---- Profissionais (30) ----
    combos: list[dict] = []
    schedules_count = 0
    for index in range(30):
        n = index + 1
        female = n % 2 == 0
        first = (FEMALE_NAMES if female else MALE_NAMES)[index % 18]
        surname = SURNAMES[index % len(SURNAMES)]
        surname2 = SURNAMES[(index + 7) % len(SURNAMES)]
        name = f"{first} {surname} {surname2}".strip()
        title = "Dra." if female else "Dr."
        display_name = f"{title} {name}"
        prof_id = f"demo-med-{n:03d}"
        user_id = f"demo-med-user-{n:03d}"
        specialty = _primary_specialty(index)
        additional = [specialty_catalog_names[(index + 5) % len(specialty_catalog_names)]]
        if n % 3 == 0:
            additional.append("Clínica Geral")
        additional = [a for a in dict.fromkeys(additional) if a != specialty]
        city, neigh = _city_neighborhood(index)
        modalities = _modality_for_index(index)
        # Combinações profissional-clínica (≥25 no total).
        linked_clinics: list[str] = []
        if PRESENCIAL in modalities:
            linked_clinics.append(clinic_ids[index % len(clinic_ids)])
            if n % 2 == 0:
                linked_clinics.append(clinic_ids[(index + 3) % len(clinic_ids)])
        for cid in linked_clinics:
            combos.append({"medicoId": prof_id, "clinicaId": cid})
        # grade de disponibilidade: entradas por clínica / online
        agenda_entries: list[dict] = []
        days = [str(d) for d in range(1, 6)]
        if n % 4 == 0:
            days.append("6")
        window_sets = [
            [{"inicio": "08:00", "fim": "12:00"}, {"inicio": "14:00", "fim": "18:00"}],
            [{"inicio": "09:00", "fim": "13:00"}, {"inicio": "15:00", "fim": "19:00"}],
            [{"inicio": "07:30", "fim": "11:30"}, {"inicio": "13:30", "fim": "17:30"}],
        ]
        windows = window_sets[n % len(window_sets)]
        schedule = {day: [dict(w) for w in windows] for day in days}
        duration = 30 if n % 3 else 45
        if PRESENCIAL in modalities:
            for cid in (linked_clinics or [None]):
                entry = {
                    "clinicaId": cid,
                    "modalidade": PRESENCIAL,
                    "duracaoConsultaMinutos": duration,
                    "fusoHorario": "America/Sao_Paulo",
                    "horariosSemana": schedule,
                    "bloqueios": [],
                }
                agenda_entries.append(entry)
                schedules_count += 1
        if ONLINE in modalities:
            online_days = {day: [{"inicio": "09:00", "fim": "17:00"}] for day in days}
            agenda_entries.append({
                "clinicaId": None,
                "modalidade": ONLINE,
                "duracaoConsultaMinutos": 30,
                "fusoHorario": "America/Sao_Paulo",
                "horariosSemana": online_days,
                "bloqueios": [],
            })
            schedules_count += 1
        # base consultation price (demonstrative)
        base_price = 120 + (index % 8) * 25 + (0 if specialty == "Clínica Geral" else 80)
        if ONLINE in modalities and PRESENCIAL not in modalities:
            base_price = 100 + (index % 6) * 20
        formacao = [f"Graduação em Medicina (demonstrativo)"]
        if n % 2 == 0:
            formacao.append(f"Residência em {specialty} (demonstrativa)")
        if n % 3 == 0:
            formacao.append(f"Especialização em {specialty} (demonstrativa)")
        fixtures["medicos"].append(
            _stamp(f"DEMO-MED-{n:03d}", {
                "id": prof_id,
                "usuarioId": user_id,
                "nome": display_name,
                "name": display_name,
                "email": f"medico.qa{n}@demo.callmed.test",
                "telefone": "(00) 0000-0000",
                "especialidade": specialty,
                "especialidades": [specialty, *additional],
                "especialidadesAdicionais": additional,
                "especialidadeIds": [],
                "descricao": (
                    f"Profissional demonstrativo {title} em {specialty}. "
                    + ("Atende presencial e online." if len(modalities) == 2
                       else "Atende somente online." if modalities == [ONLINE]
                       else "Atende somente presencial.")
                    + f" {n} anos de experiência demonstrativa em {specialty}."
                ),
                "biografia": f"Biografia fictícia para demonstração. Atuação em {specialty}.",
                "formacao": formacao,
                "experiencia": f"{n} anos (experiência demonstrativa)",
                "anosExperiencia": n,
                "crm": f"DEMO-REG-{n:04d}",
                "crmValidado": False,
                "validacaoCrm": "nao_verificado",
                "status": "ativo",
                "publicavel": True,
                "modalidades": modalities,
                "modalidade": modalities,
                "clinicaId": linked_clinics[0] if linked_clinics else None,
                "clinicaIds": linked_clinics,
                "clinicasIds": linked_clinics,
                "clinicaNome": None,
                "cidade": city,
                "bairro": neigh,
                "localizacao": f"{neigh}, {city}",
                "estado": "PE",
                "endereco": f"Atendimento demonstrativo, {neigh}, {city}",
                "valorConsulta": _fmt_brl(base_price * 100),
                "precoConsulta": _fmt_brl(base_price * 100),
                "preco": _fmt_brl(base_price * 100),
                "convenios": INSURANCE_PLANS[:1 + (n % len(INSURANCE_PLANS))],
                "idiomas": LANGUAGES[:1 + (n % len(LANGUAGES))],
                "avaliacaoDemonstrativa": round(3.8 + (n % 12) / 10, 1),
                "avaliacao": {"nota": round(3.8 + (n % 12) / 10, 1), "demonstrativa": True, "total": 5 + (n % 30)},
                "generoProfissional": "feminino" if female else "masculino",
                "agenda": {"porClinica": agenda_entries},
            })
        )

    # ---- Cobertura de cenários de matchmaking (sem inventar dados novos) ----
    # Garante variedade por especialidade + modalidade + região usando registros já criados.
    _scenario_align(fixtures, clinic_ids, specialty_catalog_names)

    # ---- Disponibilidades futuras (60+; sem sobreposição; nada no passado) ----
    # duas por profissional em dias distintos + extras; respeita modalidade.
    disp = 0
    # agrupa por profissional+agenda para evitar sobreposição na mesma agenda
    for index in range(30):
        n = index + 1
        prof_id = f"demo-med-{n:03d}"
        specialty_doctor = fixtures["medicos"][index]
        mods = specialty_doctor["modalidades"]
        linked = specialty_doctor["clinicaIds"]
        for k in range(2):
            day_offset = 1 + ((index + k * 7) % 25)
            d = reference + timedelta(days=day_offset + k)
            if d <= reference:
                d = reference + timedelta(days=1)
            hour = ["09:00", "10:30", "14:00", "15:30"][(index + k) % 4]
            for mod in mods:
                disp += 1
                clinic_id = None
                if mod == PRESENCIAL:
                    clinic_id = linked[0] if linked else None
                fixtures["disponibilidades"].append(
                    _stamp(f"DEMO-DISP-{disp:04d}", {
                        "id": f"demo-disp-{disp:04d}",
                        "medicoId": prof_id,
                        "profissionalId": prof_id,
                        "clinicaId": clinic_id,
                        "data": d.isoformat(),
                        "dia": d.isoformat(),
                        "horaInicial": hour,
                        "horaFinal": _add_minutes(hour, 30 if n % 3 else 45),
                        "horarioInicial": hour,
                        "horarioFinal": _add_minutes(hour, 30 if n % 3 else 45),
                        "modalidade": mod,
                        "modalidades": [mod],
                        "status": "disponivel",
                        "situacao": "disponivel",
                        "demonstrativo": True,
                    })
                )


    # ---- Agendamentos demonstrativos (20+; fictícios; sem notificação real) ----
    statuses = ["pendente_confirmacao", "confirmado", "reagendado", "concluido", "cancelado"]
    paciente_demo = "demo-paciente-001"
    appt_n = 0
    for k in range(24):
        prof = fixtures["medicos"][k % len(fixtures["medicos"])] if fixtures["medicos"] else None
        if prof is None:
            break
        appt_n += 1
        mods = prof["modalidades"]
        modality = mods[appt_n % len(mods)]
        linked = prof["clinicaIds"]
        clinic_id = None
        if modality == PRESENCIAL:
            clinic_id = linked[0] if linked else None
        if appt_n % 3 == 0:
            d = reference - timedelta(days=appt_n + 1)
            status = "concluido" if appt_n % 2 else "cancelado"
        else:
            d = reference + timedelta(days=appt_n)
            status = statuses[appt_n % len(statuses)]
            if d <= reference:
                d = reference + timedelta(days=1)
        if d == reference:
            d = reference + timedelta(days=1)
        hour = ["09:00", "10:30", "14:00", "15:30"][appt_n % 4]
        appointment_id = f"demo-agd-{appt_n:03d}"
        code = f"DEMO-AGD-{appt_n:03d}"
        fixtures["agendamentos"].append(
            _stamp(code, {
                "id": appointment_id,
                "pacienteId": paciente_demo,
                "paciente_id": paciente_demo,
                "pacienteNome": "Paciente Demonstrativo",
                "medicoId": prof["id"],
                "medico_id": prof["id"],
                "medicoNome": prof["nome"],
                "medicoEspecialidade": prof["especialidade"],
                "clinicaId": clinic_id,
                "clinica_id": clinic_id,
                "data": d.isoformat(),
                "hora": hour,
                "horario": hour,
                "status": status,
                "slotAtivo": status in ("pendente_confirmacao", "confirmado", "reagendado"),
                "duracaoMinutos": 30,
                "modalidade": modality,
                "especialidade": prof["especialidade"],
                "observacoes": "Consulta demonstrativa fictícia; sem atendimento real.",
                "isDemo": True,
                "is_demo": True,
                "dataOrigin": "demo",
                "origem": "demo",
                "demonstrativo": True,
            })
        )
        fixtures["notificacoes"].append(
            _stamp(f"DEMO-NOT-{appt_n:03d}", {
                "id": f"demo-not-{appt_n:03d}",
                "usuarioId": paciente_demo,
                "tipo": "agendamento",
                "categoria": "agendamento",
                "titulo": "Consulta demonstrativa",
                "mensagem": f"Consulta fictícia {appointment_id} ({modality}) - sem notificação real.",
                "referenciaTipo": "agendamento",
                "referenciaId": appointment_id,
                "lida": appt_n % 2 == 0,
                "lidaEm": None,
                "isDemo": True,
                "is_demo": True,
                "dataOrigin": "demo",
                "origem": "demo",
            })
        )

    return fixtures



def _scenario_align(fixtures, clinic_ids, specialty_names):
    """Distribui especialidade/modalidade/região entre os 30 já criados (idempotente)."""
    medicos = fixtures["medicos"]
    # profissionais-chave com presença + online + Recife quando aplicável
    for i, m in enumerate(medicos):
        mods = m["modalidades"]
        cidade, neigh = _city_neighborhood(i)
        # metade da rede ancorada em Recife para cenários presenciais
        if i % 2 == 0 and "PRESENCIAL" in mods:
            m["cidade"] = "Recife"
            m["localizacao"] = f"{neigh}, Recife"
            m["endereco"] = f"Atendimento demonstrativo, {neigh}, Recife"

def _add_minutes(hhmm: str, minutes: int) -> str:
    h, m = map(int, hhmm.split(":"))
    total = h * 60 + m + minutes
    return f"{(total // 60) % 24:02d}:{total % 60:02d}"


def counts(today: date | None = None) -> dict[str, int]:
    data = build_demo_dataset(today)
    combos = sum(len(m["clinicaIds"]) for m in data["medicos"])
    schedules = sum(len(m["agenda"].get("porClinica", [])) for m in data["medicos"])
    return {
        "profissionais": len(data["medicos"]),
        "clinicas": len(data["clinicas"]),
        "especialidades": len(data["especialidades"]),
        "grades_disponibilidade": schedules,
        "combinacoes_profissional_clinica": combos,
        "disponibilidades_futuras": len(data["disponibilidades"]),
        "agendamentos_demonstrativos": len(data["agendamentos"]),
    }
