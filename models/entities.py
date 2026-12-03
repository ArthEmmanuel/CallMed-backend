from typing import TypedDict


class User(TypedDict, total=False):
    id: int | str
    nome: str
    email: str
    senha: str
    tipo: str
    tipoClinica: str
    telefone: str


class AccessibilityPreferences(TypedDict, total=False):
    fontSize: str
    lineSpacing: str
    theme: str
    contrast: str
    colorPalette: str
    reduceMotion: bool
    underlineLinks: bool
    readableFont: bool


class Patient(TypedDict, total=False):
    id: int | str
    usuarioId: int | str
    nome: str
    email: str
    telefone: str
    dataNascimento: str
    data_nascimento: str
    status: str


class Doctor(TypedDict, total=False):
    id: int | str
    usuarioId: int | str
    nome: str
    email: str
    telefone: str
    generoProfissional: str | None
    especialidade: str
    especialidades: list[str]
    especialidadeIds: list[int | str]
    crm: str
    crmValidado: bool
    perfil: dict
    status: str
    # Modalidades canônicas PRESENCIAL/ONLINE (fonte: services.modality).
    modalidades: list[str]
    modalidade: str | list[str]
    clinicaId: int | str
    clinicaIds: list[int | str]
    clinicasIds: list[int | str]
    clinicaNome: str
    cidade: str
    bairro: str
    localizacao: str
    agenda: dict | list
    valorConsulta: float
    precoConsulta: float
    convenios: list[str]
    idiomas: list[str]
    # Transparência: registro fictício; nunca verificado.
    is_demo: bool
    isDemo: bool
    origem: str
    dataOrigin: str
    demoCode: str
    perfilDemonstrativo: bool
    verificado: bool
    criadoEm: str
    atualizadoEm: str


class Clinic(TypedDict, total=False):
    id: int | str
    nome: str
    name: str
    descricao: str
    cidade: str
    bairro: str
    localizacao: str
    endereco: str
    especialidades: list[str]
    modalidades: list[str]  # PRESENCIAL/ONLINE
    modalidade: str | list[str]
    horarios: dict
    servicos: list[str]
    status: str
    is_demo: bool
    isDemo: bool
    origem: str
    dataOrigin: str
    demoCode: str


class Availability(TypedDict, total=False):
    id: int | str
    medicoId: int | str
    profissionalId: int | str
    clinicaId: int | str
    data: str
    dia: str
    horaInicial: str
    horaFinal: str
    horarioInicial: str
    horarioFinal: str
    modalidade: str  # PRESENCIAL/ONLINE
    status: str
    situacao: str
    is_demo: bool
    isDemo: bool
    origem: str


class TriageConversation(TypedDict, total=False):
    id: str
    usuarioId: int | str
    pacienteId: int | str
    status: str
    estado: str
    dados: dict
    mensagens: list[dict]
    preferencias: dict
    matchmaking: dict
    criadoEm: str
    atualizadoEm: str
