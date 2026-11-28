# CallMed Backend

API REST da CallMed, construída com Python e Flask. Este repositório contém
as rotas HTTP, autenticação, validações e regras de negócio. Em produção, a
API conecta diretamente ao MongoDB Atlas por variáveis seguras no Railway; o
projeto separado `CallMed-Banco-de-dados` é opcional e serve apenas à
configuração local legada.

> **GitHub não executa esta API.** GitHub armazena o código e pode automatizar
> o deploy com Actions; para executar Flask é necessário um host com suporte
> a Python/WSGI. GitHub Pages serve conteúdo estático e não hospeda este backend.

## Conteúdo

- [Tutorial rápido](#tutorial-rápido)
- [Requisitos](#requisitos)
- [Instalação e execução local](#instalação-e-execução-local)
- [Configuração de ambiente](#configuração-de-ambiente)
- [Banco de dados separado](#banco-de-dados-separado)
- [Arquitetura](#arquitetura)
- [Autenticação e autorização](#autenticação-e-autorização)
- [Rotas da API](#rotas-da-api)
- [Exemplos de uso](#exemplos-de-uso)
- [Publicação em produção](#publicação-em-produção-netlify-railway-e-mongodb-atlas)
- [Segurança e publicação no GitHub](#segurança-e-publicação-no-github)
- [Testes](#testes)
- [Resolução de problemas](#resolução-de-problemas)

## Requisitos

- Python 3.10 ou superior instalado.
- Node.js 20 ou superior e npm para executar o frontend React.
- Para desenvolvimento local, Python, o backend e uma instância MongoDB
  acessível. O projeto `CallMed-Banco-de-dados` ao lado do backend é opcional
  quando `MONGO_URI` está configurada diretamente.
- Para produção, contas nos serviços Netlify, Railway e MongoDB Atlas.

## Tutorial rápido

Para testar os três acessos localmente, use `run_demo.py`; ele carrega fixtures
em memória e descarta alterações ao reiniciar. No serviço principal, os botões
de exemplo autenticam contas já existentes no MongoDB. Ative
`DEMO_LOGIN_ENABLED=true` somente quando o banco contiver dados fictícios e
confirme que as três contas de exemplo com senha `123456` estão cadastradas.
Elas não são criadas automaticamente. Alterações, inclusive as do
administrador, ficam persistidas no banco.

### Windows (PowerShell)

Na primeira execução, abra um terminal na pasta `CallMed-backend`:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Inicie o backend local de demonstração:

```powershell
.\.venv\Scripts\python.exe run_demo.py
```

Para conectar um MongoDB persistente em vez dos dados de demonstração, crie
`.env` com `SECRET_KEY`, `MONGO_URI` e `DB_NAME` e execute `app.py`.

Para iniciar o frontend React, abra um **segundo terminal** na pasta `Callmed-react`:

```powershell
Set-Location ..\Callmed-react
npm install
Copy-Item .env.example .env
npm run dev
```

### Linux

Na primeira execução, abra um terminal na pasta `CallMed-backend`:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Inicie o backend local de demonstração:

```bash
.venv/bin/python run_demo.py
```

Para conectar um MongoDB persistente em vez dos dados de demonstração, crie
`.env` com `SECRET_KEY`, `MONGO_URI` e `DB_NAME` e execute `app.py`.

Para iniciar o frontend React, abra um **segundo terminal** na pasta `Callmed-react`:

```bash
npm install
test -f .env || cp .env.example .env
npm run dev
```

Abra `http://localhost:5173`. Mantenha os dois terminais abertos enquanto usa
o sistema e pressione `Ctrl+C` em cada um para encerrar.

## Instalação e execução local

### 1. Configure o banco e os arquivos de ambiente

O backend usa `CallMed-Banco-de-dados` para conectar ao MongoDB. Configure
`MONGO_URI` e `DB_NAME` no `.env` desse projeto, que deve ficar ao lado do
backend:

```text
CallMed/
├── CallMed-backend/
└── CallMed-Banco-de-dados/
```

Na pasta `CallMed-backend`, copie `.env.example` para `.env` somente se o
arquivo ainda não existir e substitua `SECRET_KEY=replace-with-a-random-secret`
por uma chave aleatória. Para gerar uma, use
`py -c "import secrets; print(secrets.token_hex(32))"` no Windows ou
`python3 -c "import secrets; print(secrets.token_hex(32))"` no Linux. Nunca
publique o `.env`.

### 2. Instale as dependências e inicie a API

Execute os comandos a partir da pasta `CallMed-backend`. O ambiente virtual
isola as dependências do projeto e não precisa ser ativado. Para os três
logins de demonstração sem banco persistente, inicie `run_demo.py` no lugar de
`app.py`; esse servidor não acessa MongoDB e é somente para desenvolvimento.

**Windows (PowerShell):**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe app.py
```

**Linux:**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp -n .env.example .env
.venv/bin/python app.py
```

Antes de iniciar, confirme que `.env` existe e contém sua `SECRET_KEY`.
Os comandos de cópia preservam um `.env` já configurado. A API estará em
`http://127.0.0.1:5000`; confira se iniciou em
`http://127.0.0.1:5000/api/health` e encerre com `Ctrl+C`.

> No Windows, se `py` não estiver disponível, use `python` no lugar. Para
> desenvolvimento local, execute `app.py` com o Python do ambiente virtual,
> como nos comandos acima. O Gunicorn é instalado apenas fora do Windows e
> destina-se ao deploy.

### 3. Inicie o frontend React

Com a API rodando, abra um segundo terminal na pasta `Callmed-react`:

```bash
npm install
```

Copie `.env.example` para `.env` se ainda não existir; o valor local
`VITE_API_URL=http://127.0.0.1:5000/api` já aponta para a API local. Inicie o
frontend e abra `http://localhost:5173`:

```bash
npm run dev
```

## Configuração de ambiente

O arquivo [.env.example](.env.example) contém valores de exemplo, sem
credenciais reais. Use-o como ponto de partida para o `.env` local, que é
ignorado pelo Git.

| Variável | Padrão | Onde configurar | Descrição |
| --- | --- | --- | --- |
| `API_HOST` | `127.0.0.1` | Backend local | Interface de rede usada pela API. |
| `API_PORT` | `5000` | Backend local | Porta usada pela API; deve ser um inteiro entre 1 e 65535. |
| `FLASK_DEBUG` | `false` | Backend | Ativa o debugger do Flask. Mantenha desativado fora do desenvolvimento local. |
| `CORS_ORIGINS` | `http://localhost:5500,http://127.0.0.1:5500,http://localhost:5173,http://127.0.0.1:5173` | Backend/host | Origens autorizadas, separadas por vírgula. Em produção, informe a origem HTTPS exata do frontend. |
| `SECRET_KEY` | Obrigatória | Backend/host | Chave aleatória privada usada para assinar os tokens de autenticação. Não reutilize senha ou URI MongoDB. |
| `TOKEN_MAX_AGE_SECONDS` | `3600` | Backend/host | Validade do token em segundos; permitido de 60 a 604800. |
| `DATABASE_PROJECT_PATH` | Vazio | Backend local (opcional) | Caminho para o projeto de dados legado, usado somente quando `MONGO_URI` não está definido. Em produção não é necessário. |
| `MONGO_URI` | Obrigatória | Backend/host | URI privada do MongoDB Atlas (ou outro servidor MongoDB acessível pelo host). |
| `DB_NAME` | `callmed` | Backend/host | Nome do banco MongoDB. |
| `PORT` | Fornecida pelo host, quando aplicável | Host de deploy | Porta pública interna do processo Gunicorn. Não é a variável usada pelo `python app.py`. |

Gere `SECRET_KEY` com `python -c "import secrets; print(secrets.token_hex(32))"`
e configure-a somente no `.env` local ou no gerenciador de variáveis/segredos
do host.

## Banco de dados separado

O backend **não usa `db.json` como persistência**. Em produção ele conecta
diretamente ao MongoDB usando `MONGO_URI` e `DB_NAME` do ambiente do host; não
precisa que o repositório `CallMed-Banco-de-dados` esteja instalado junto.
Esse repositório oficial está clonado ao lado do backend neste workspace e,
localmente, o backend pode carregar seu `database.py` para reutilizar a conexão
e as collections, incluindo `triagens`, usada pela triagem conversacional.

| Dados | Collection |
| --- | --- |
| Usuários | `usuarios` |
| Pacientes | `pacientes` |
| Médicos | `medicos` |
| Clínicas | `clinicas` |
| Agendamentos | `agendamentos` |
| Histórico da API | `logs` |
| Configuração global | `configuracoes` |
| Especialidades | `especialidades` |
| Configurações por usuário | `configuracoes_usuario` |
| Conversas de triagem | `triagens` |

O projeto de dados também expõe `especialidades` e `configuracoes_usuario`;
as rotas atuais do backend não as utilizam. O `_id` MongoDB é convertido para
um ID serializável quando necessário. Os documentos legados com campo `id`
continuam sendo consultados por esse campo.

Se `MONGO_URI` estiver definido, o backend cria a conexão MongoDB diretamente
e ignora `DATABASE_PROJECT_PATH`. Sem essa variável, tenta carregar o
`CallMed-Banco-de-dados/database.py` ao lado do backend, que pode ler seu
próprio `.env`. `DATABASE_PROJECT_PATH` permite apontar explicitamente a esse
módulo.

**Atenção:** credenciais que tenham sido publicadas no histórico Git do
repositório de dados precisam ser rotacionadas no MongoDB. Remover o arquivo
atual ou excluí-lo do índice local não apaga credenciais dos commits antigos.

O `db.json` legado pode existir localmente, mas não é lido, atualizado ou
utilizado como banco pelo backend.

## Arquitetura

```text
CallMed-backend/
├── app.py
├── run_demo.py     Servidor local com fixtures, sem persistência
├── config/          Configuração e carregamento de variáveis de ambiente
├── auth/            Decorators de autenticação e autorização
├── routes/          URLs, métodos HTTP e Flask Blueprints
├── controllers/     Conversão entre HTTP/JSON e chamadas dos services
├── services/        Regras de negócio, validações e coordenação
├── repositories/    Contrato de dados e integração com collections externas
├── models/          Representações simples de entidades
├── test_backend.py  Testes da API e do repository
├── requirements.txt
└── .env.example
```

Fluxo principal: **cliente → route → controller → service → repository →
collections MongoDB do projeto separado**.

`app.py` cria a aplicação Flask, configura CORS, compõe as dependências e
registra os Blueprints. Não contém operações CRUD nem consultas MongoDB.

## Autenticação e autorização

- `POST /api/login` recebe `email` e `senha` e retorna um token Bearer
  temporizado e dados públicos do usuário.
- Senhas novas são armazenadas com hash. Quando uma senha antiga em texto
  simples é validada com sucesso, ela é substituída por hash.
- Respostas de usuário não devem incluir senha, hash ou configuração secreta.
- Rotas protegidas exigem `Authorization: Bearer <token>`.
- Tokens expiram após `TOKEN_MAX_AGE_SECONDS`; não há endpoint de refresh ou
  logout no momento.
- Usuários podem acessar os próprios recursos conforme o perfil. Operações
  administrativas requerem um usuário com perfil `admin`.
- Administradores são usuários em `usuarios` com `tipoClinica: "admin"` ou
  `tipo: "admin"`. O cadastro público não permite criar administradores.
- A API não fornece um fluxo público para criar a primeira conta administradora;
  essa conta deve ser provisionada de forma controlada no sistema de dados.
- O frontend deve guardar o token de forma segura e enviá-lo nas chamadas
  autenticadas. O token não deve ser colocado no código-fonte nem em URLs.

## Rotas da API

`Público` não exige token. `Token` exige um Bearer válido. `Admin` exige token
de usuário administrador. As restrições por proprietário/perfil também se
aplicam às rotas indicadas como `Token`.

| Método | Rota | Acesso | Descrição |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Público | Verificação de vida da API. |
| `GET` | `/api/healthz` | Público | Verificação alternativa de vida. |
| `POST` | `/api/login` | Público | Login com `email` e `senha`. |
| `POST` | `/api/cadastro` | Público | Cadastro de usuário; não permite criar admin. |
| `GET`, `POST` | `/api/usuarios` | Admin | Lista ou cria usuários. |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/usuarios/<id>` | Token | Consulta, atualiza ou exclui o próprio usuário; admin pode administrar outros. |
| `GET`, `POST` | `/api/administradores` | Admin | Lista ou cria usuários administradores. |
| `GET`, `PUT`, `DELETE` | `/api/administradores/<admin_id>` | Admin | Consulta, atualiza ou exclui um administrador. |
| `GET`, `PUT` | `/api/perfil/<usuario_id>` | Token | Consulta ou atualiza o próprio perfil; admin pode acessar outros. |
| `GET`, `POST` | `/api/medicos` | Token | Lista médicos ou cria/atualiza perfil permitido. |
| `GET`, `PUT`, `DELETE` | `/api/medicos/<medico_id>` | Token | Consulta, atualiza ou exclui médico segundo perfil/permissão. |
| `GET` | `/api/medicos/<medico_id>/disponibilidade` | Token | Consulta horários; aceita `data` e parâmetros `hora` repetidos. |
| `GET`, `POST` | `/api/pacientes` | Token | Lista (admin) ou cria/atualiza perfil permitido. |
| `GET`, `PUT`, `DELETE` | `/api/pacientes/<paciente_id>` | Token | Consulta, atualiza ou exclui paciente segundo perfil/permissão. |
| `GET` | `/api/clinicas` | Token | Lista clínicas para descoberta autenticada. |
| `POST` | `/api/clinicas` | Admin | Cria clínicas. |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/clinicas/<clinica_id>` | Admin | Consulta, atualiza ou exclui clínica. |
| `GET`, `POST` | `/api/especialidades` | Token para leitura; Admin para criação | Lista ou cria especialidades. |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/especialidades/<especialidade_id>` | Token para leitura; Admin para alteração/exclusão | Consulta, atualiza ou exclui especialidade. |
| `GET`, `POST` | `/api/agendamentos` | Token | Lista agendamentos permitidos ou cria/atualiza agendamento; aceita `triagemId` opcional. |
| `GET`, `PUT`, `DELETE` | `/api/agendamentos/<agendamento_id>` | Token | Consulta, atualiza ou exclui agendamento permitido. |
| `GET`, `POST` | `/api/agenda` | Token | Compatibilidade com o contrato legado da agenda. |
| `DELETE` | `/api/agenda/<agendamento_id>` | Token | Exclui agendamento legado permitido. |
| `GET`, `POST` | `/api/historico` | Admin | Lista ou cria registros em `logs`. |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/historico/<historico_id>` | Admin | Consulta, atualiza ou exclui um registro do histórico. |
| `GET`, `POST`, `PUT`, `PATCH`, `DELETE` | `/api/config` | Admin | Lê, cria/mescla, substitui, mescla parcialmente ou exclui a configuração global. |
| `GET`, `POST` | `/api/configuracoes-usuario` | Token | Lista as próprias configurações (admin lista todas) ou cria uma configuração vinculada ao usuário autenticado. |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/configuracoes-usuario/<configuracao_id>` | Token | Consulta, atualiza ou exclui configuração própria; admin pode administrar todas. |
| `POST` | `/api/triagem` | Token | Gera triagem e recomendações. |
| `POST` | `/api/matchmaking` | Token | Recomenda profissionais por necessidade ou triagem concluída (`triagemId`); pode receber `especialidade` selecionada e `data`/`hora`. |
| `GET`, `POST` | `/api/triagem/conversas` | Token | Lista conversas próprias ou inicia uma nova triagem conversacional. |
| `GET`, `PATCH`, `DELETE` | `/api/triagem/conversas/<conversa_id>` | Token | Consulta, corrige os campos estruturados ou exclui conversa própria. |
| `POST` | `/api/triagem/conversas/<conversa_id>/mensagens` | Token | Envia uma resposta e continua a conversa do estado salvo. |

O cadastro público de paciente cria o usuário e seu perfil vinculado. Para
cadastrar um médico, envie `tipo: "clinica"`, `tipoClinica: "medico"`,
`especialidade` e `crm`; a API cria o perfil profissional vinculado ao usuário.
O cadastro público não permite criar administradores. O agendamento exige
paciente e médico existentes, data e horário válidos; nomes, telefone e
especialidade são preenchidos com os dados disponíveis. Um horário ocupado
retorna conflito. As respostas mantêm aliases camelCase/snake_case legados
quando aplicável.

Clínicas, especialidades e registros de histórico usam documentos JSON com ID
gerenciado pela API; suas propriedades seguem os documentos já armazenados nas
collections. As configurações globais são tratadas como documento singleton:
`POST` mescla os campos enviados, `PUT` substitui os campos configurados,
`PATCH` mescla parcialmente e `DELETE` remove o documento atual. Configurações
por usuário aceitam propriedades JSON do cliente, mas o vínculo `usuarioId` é
definido e protegido pela API; usuários só acessam as próprias configurações.

Triagem e matchmaking permanecem operações (`POST /api/triagem` e
`POST /api/matchmaking`), não recursos com CRUD. CRUD de triagem/matchmaking
fica fora do escopo atual.

### Triagem conversacional

O fluxo conversacional novo é separado da rota legada `POST /api/triagem`. Ele
usa `triagens` para salvar o estado da conversa e funciona sem serviço externo
de IA: classifica palavras/expressões conhecidas, reconhece algumas dúvidas
frequentes, guarda as mensagens, pergunta um dado por vez e permite correções
estruturadas usando `PATCH`. As respostas são regras do sistema, não texto
gerado por um profissional ou por um modelo de linguagem. A interpretação é
limitada; erros de digitação ou descrições ambíguas podem não ser reconhecidos
corretamente.

O chatbot aceita saudações, explica suas limitações, pode repetir perguntas e
responde dúvidas sobre triagem, agendamento, diagnóstico e medicamentos sem
interromper o estado da conversa. Usa linguagem acolhedora, mas não substitui
avaliação profissional, não diagnostica e não recomenda remédios. Na área da
clínica, o assistente também responde dúvidas simples usando a quantidade de
médicos e agendamentos carregados, sem exibir dados pessoais de pacientes no
chat.

Estados atuais: `collecting_symptoms`, `safety_review`, `asking_followup`,
`triage_summary`, `collecting_preferences`, `pending_matchmaking` e
`urgent_referral`. As respostas estruturadas e mensagens ficam ligadas ao ID do
usuário autenticado; o acesso de outro usuário retorna `403`. O paciente pode
excluir a sessão. O histórico não tem expiração automática configurada.

Para iniciar, um paciente autenticado envia `POST /api/triagem/conversas` com
corpo `{}`. Um administrador deve fornecer `{"pacienteId": 123}`. A API retorna
o ID e a primeira mensagem. Para responder, use
`POST /api/triagem/conversas/<conversa_id>/mensagens` com
`{"mensagem":"texto livre"}`. A resposta traz o novo estado, os campos
estruturados e a próxima mensagem. `PATCH` aceita um objeto `correcoes` com
campos permitidos como `queixa_principal`, `localizacao`, `duracao`,
`intensidade`, `evolucao`, `sintomas_associados` ou `impacto`; não permite
apagar um estado `urgent_referral`.

A triagem apresenta um aviso não diagnóstico e procura apenas sinais de alerta
explícitos e combinações conservadoras. Quando um alerta é detectado, interrompe
as perguntas e recomenda atendimento de emergência/SAMU 192 no Brasil. Para
risco imediato de autoagressão também informa o CVV 188 como apoio emocional,
sem substituir emergência. Uma detecção automática não diagnostica nem exclui
emergências: se houver preocupação, procure avaliação profissional mesmo que
o sistema não tenha identificado alerta.

As regras de segurança atuais são versionadas (`draft-2`) e apontam para
referências públicas:

- Ministério da Saúde — [SAMU 192](https://www.gov.br/saude/pt-br/composicao/saes/samu-192),
  orientação brasileira de acionamento do serviço de emergência.
- CDC — [Signs and Symptoms of Stroke](https://www.cdc.gov/stroke/signs-symptoms/index.html),
  sinais súbitos de AVC.
- NHS — [Chest pain](https://www.nhs.uk/symptoms/chest-pain/) e
  [Anaphylaxis](https://www.nhs.uk/conditions/anaphylaxis/), sinais associados
  a urgência.
- CVV — [apoio emocional pelo 188](https://cvv.org.br/).

As associações sintoma/categoria → especialidade são preliminares, baseadas
em regras locais versionadas (`draft-2`), não constituem protocolo clínico e
ainda exigem revisão/aprovação de profissional de saúde. Não há modelo externo
de linguagem configurado. O texto permanece no backend e no banco do projeto;
nenhum provedor externo recebe sintomas.

Quando a conversa chega a `pending_matchmaking`, o frontend pode enviar seu
`triagemId` para `POST /api/matchmaking`. O backend revalida a propriedade e o
estado da conversa, recalcula as opções a partir do catálogo atual e aceita
somente uma especialidade sugerida e ainda cadastrada. O usuário também pode
escolher uma das alternativas exibidas. A busca retorna apenas perfis ativos
com especialidade correspondente; não calcula percentual de compatibilidade
nem transforma conveniência em adequação clínica. Sinais de urgência
identificados interrompem também a busca direta.

Se `data` e `hora` forem enviados juntos, a rota verifica o conflito com
agendamentos persistidos. Sem ambos, a resposta indica que a disponibilidade
não foi verificada. O sistema atual não armazena uma escala individual por
médico: a rota de disponibilidade usa a grade padrão CallMed e considera os
agendamentos existentes, e consultas só aceitam horários dessa grade.
Portanto, horários retornados não confirmam a escala externa do profissional;
confirme com a clínica. O matchmaking informa
especialidade relacionada, mas não consulta distância, modalidade nem vínculo
com clínica porque esses critérios não estão representados de forma
consistente nos perfis usados pela API.

Ao criar uma consulta a partir de uma triagem, o frontend envia `triagemId`.
A API confirma que a triagem pertence ao mesmo paciente e persiste a referência
em `agendamentos`, permitindo recuperar a associação sem copiar o histórico
clínico para o documento da consulta. As consultas continuam sujeitas à
validação de conflito e à autorização por perfil.

Conversas contêm informação de saúde e devem ser tratadas como dados pessoais
sensíveis. O deploy deve usar HTTPS, controles de acesso restritos, usuário
MongoDB com permissões mínimas e política de retenção/eliminação definida pelo
responsável pelo serviço. A exclusão pela API não substitui uma política de
retenção nem a gestão de backups.

Erros da API são JSON. Códigos relevantes: `400` entrada inválida, `401`
credenciais/token inválidos ou ausentes, `403` sem permissão, `404` recurso
inexistente, `409` conflito/duplicidade e `500` erro interno. Stack traces e
segredos não são enviados na resposta.

### CallMed AI: arquitetura e decisão do provedor

O CallMed mantém a orquestração e as regras no backend: `TriageService`
controla o contexto e as perguntas; `triage_rules.py` normaliza relatos,
extrai campos, aplica a checagem de alertas e relaciona categorias às
especialidades cadastradas; `MatchmakingService` volta a validar a seleção
contra o catálogo e os profissionais ativos. `services/ai_provider.py` define
o contrato substituível de interpretação semântica. O modelo pode extrair
somente campos de relato e sugerir qual campo perguntar a seguir. Ele não
classifica urgência, não escolhe médicos, não define horários e não agenda.

O modo padrão `AI_PROVIDER=rules` usa somente as regras locais já existentes e
é identificado pela API como `regras_locais`; não representa uma chamada a um
LLM. O candidato externo implementado é OpenAI Responses API, com saída
estruturada em JSON Schema, validação independente no backend e `store=false`.
O adapter envia apenas a mensagem atual e um conjunto pequeno de campos já
coletados, sem IDs de paciente, e remove e-mails, telefones e CPFs detectáveis.
Isso reduz dados enviados, mas não garante anonimização completa.

Quando esse provedor está habilitado, cada conversa pede autorização antes
da coleta de sintomas para interpretação externa. Depois do aceite, a mensagem
atual e os campos clínicos selecionados do relato podem ser enviados; a resposta
de consentimento não é enviada. Se a pessoa recusar, a conversa segue com regras
locais. Uma resposta ambígua não libera o provedor e não fica salva como relato.
O paciente também pode revogar a autorização durante a conversa; as mensagens
seguintes usam somente regras locais. O operador ainda precisa habilitar
`AI_EXTERNAL_DATA_APPROVED` no Railway; essa trava não substitui a autorização
de cada paciente.

#### Escolha e limitações da avaliação

O requisito de implantação em nuvem exclui Ollama/modelos locais. Não há
credencial de IA configurada neste ambiente, portanto não foi possível medir
qualidade real em português brasileiro, latência ou custo, nem executar uma
requisição externa. `gpt-4.1-mini` é apenas o modelo candidato configurável,
não um modelo validado para uso clínico. Google Gemini e Anthropic Claude também
documentam saída estruturada; sem credenciais e avaliação no mesmo conjunto
sintético, não há evidência para declarar um vencedor por qualidade. A escolha
do adapter OpenAI reduz a integração inicial a um provedor e permite saída
estruturada no Responses API. Custos dependem do modelo, volume e tamanho das
mensagens; consulte a [tabela oficial de preços](https://openai.com/api/pricing/)
antes de habilitar e defina limites/orçamento no projeto.

As referências consultadas em 2026-11-27 documentam saída JSON com schema na
[OpenAI](https://platform.openai.com/docs/guides/structured-outputs), no
[Gemini](https://ai.google.dev/gemini-api/docs/structured-output) e no
[Claude](https://platform.claude.com/docs/en/build-with-claude/structured-outputs).
Para OpenAI API, o material de dados informa retenção padrão de logs de abuso
por até 30 dias; controles de retenção reduzida dependem de elegibilidade e
aprovação ([controles de dados](https://platform.openai.com/docs/guides/your-data)).
O contrato de serviços exige Healthcare Addendum antes de processar dados que
se enquadrem como PHI sob HIPAA. Isso não substitui a análise do controlador
sobre LGPD, consentimento, transferência internacional, retenção e base legal
para dados sensíveis brasileiros
([Services Agreement](https://openai.com/policies/services-agreement/)).

Não há corpus clínico revisado e versionado para RAG neste repositório. As
URLs oficiais em `SOURCES` são referências de segurança, não documentos
ingeridos nem uma base de conhecimento pesquisável. As regras de associação
entre sintomas e especialidades são rascunhos internos (`draft-2`) e aguardam
revisão profissional. Um RAG não foi criado com buscas ou documentos aleatórios;
ele só deve ser adicionado depois de aprovar, versionar e registrar a origem de
um corpus clínico adequado. A checagem de urgência também permanece rascunho e
não foi validada por profissional de saúde.

#### Configuração e falhas

Para desenvolvimento, mantenha `AI_PROVIDER=rules`. Para habilitar o candidato
externo no Railway, configure no ambiente privado do backend:

```text
AI_PROVIDER=openai
OPENAI_API_KEY=<chave fornecida pelo responsável do projeto>
OPENAI_MODEL=gpt-4.1-mini
AI_EXTERNAL_DATA_APPROVED=true
```

`AI_EXTERNAL_DATA_APPROVED=true` é uma trava operacional, não uma certificação
de conformidade nem substitui o consentimento explícito pedido em cada conversa.
Só a habilite após revisar contrato, privacidade, base legal, retenção e
controles de acesso para o uso pretendido. Nunca
configure a chave no React ou no repositório. O `.env.example` contém apenas
nomes e placeholders. Sem a chave ou sem a aprovação explícita, o provedor
externo não inicia; a aplicação não finge uma resposta de IA. Timeout, limite
de requisições, erro do provedor ou JSON inválido retornam `503`, não aplicam
uma interpretação e preservam a conversa já salva. O texto submetido continua
no campo do frontend para que o paciente possa tentar novamente.

Sem provedor externo, testes unitários usam interpretações sintéticas somente
em mocks e validam schema, redaction, integração e falha. Eles não comprovam
qualidade semântica do modelo. Antes de produção, execute uma avaliação cega com
casos sintéticos aprovados por profissionais e uma conta/API autorizada; não
use dados reais de pacientes para esse benchmark.

## Exemplos de uso

### Login

```bash
curl -X POST "http://127.0.0.1:5000/api/login" \
  -H "Content-Type: application/json" \
  -d '{"email":"usuario@exemplo.com","senha":"sua-senha"}'
```

A resposta inclui `token`, `tipo_token`, `expires_in` e `usuario`, sem senha.
Use o token retornado nas rotas protegidas:

```bash
curl "http://127.0.0.1:5000/api/medicos" \
  -H "Authorization: Bearer <TOKEN_RECEBIDO_NO_LOGIN>"
```

### Cadastro

```bash
curl -X POST "http://127.0.0.1:5000/api/cadastro" \
  -H "Content-Type: application/json" \
  -d '{"nome":"Paciente Exemplo","email":"paciente@example.com","senha":"senha-forte","tipo":"paciente"}'
```

### Agendamento

```bash
curl -X POST "http://127.0.0.1:5000/api/agendamentos" \
  -H "Authorization: Bearer <TOKEN_RECEBIDO_NO_LOGIN>" \
  -H "Content-Type: application/json" \
  -d '{"pacienteId":1,"medicoId":2,"data":"2030-01-15","hora":"10:00"}'
```

Os IDs, data, horário e relações devem corresponder a registros existentes e
às permissões do usuário autenticado.

## Publicação em produção: Netlify, Railway e MongoDB Atlas

O frontend React é publicado no Netlify, a API Flask no Railway e os dados
ficam no MongoDB Atlas. Configure os endereços HTTPS e credenciais nos painéis
dos serviços; não grave segredos no repositório.

### 1. Criar o cluster MongoDB Atlas

1. Crie um projeto e cluster no MongoDB Atlas.
2. Crie um usuário de banco com a função `readWrite` somente no banco
   `callmed`.
   Gere a URI de conexão do driver Python e guarde-a como segredo; não a
   publique nem envie em mensagens. Se a senha tiver caracteres especiais,
   codifique-os conforme instruído pelo Atlas.

### 2. Publicar a API no Railway

1. Publique `CallMed-backend` no GitHub e crie um serviço Railway conectado
   ao repositório. Configure `MONGO_URI`, `DB_NAME=callmed`, uma `SECRET_KEY`
   forte e `CORS_ORIGINS` com a origem HTTPS do Netlify.
2. Para ativar os três logins de exemplo na mesma base, configure
   `DEMO_LOGIN_ENABLED=true` no serviço principal e redeploy. Antes, confirme
   que as contas de exemplo existem no MongoDB; a aplicação não as semeia.
   Cada login de exemplo usa senha `123456` e pode modificar dados da base.
3. Use a URL HTTPS gerada pelo Railway para `/api/health` e para o frontend.

### 3. Publicar o frontend no Netlify

1. Conecte `Callmed-react` ao Netlify. `netlify.toml` configura
   `npm run build`, publicação de `dist` e fallback das rotas React.
2. Configure `VITE_API_URL=https://<URL-DO-RAILWAY>/api` e publique. A mesma
   URL atende o login normal e os botões de demonstração.
3. Teste `/api/health`, os três botões de exemplo, cadastro e login normal
   pelo site publicado. Se trocar o domínio do Netlify, atualize também
   `CORS_ORIGINS` no Railway.

Os domínios e segredos do Atlas são configurados nos painéis dos provedores,
não no repositório. O endpoint `/api/health` confirma que o processo da API
está acessível, mas cadastro/login devem ser testados para validar também o
MongoDB e a configuração de CORS do domínio Netlify.

Os segredos devem ser configurados no painel do provedor que executa a API.
GitHub Actions Secrets não se tornam automaticamente variáveis de ambiente do
Railway e não devem ser impressos nos logs.

O modo de produção abre a conexão usando `MONGO_URI` e `DB_NAME`, portanto
funciona mesmo quando somente o repositório do backend é implantado. Se
`MONGO_URI` estiver ausente, o modo legado tenta encontrar
`CallMed-Banco-de-dados/database.py` localmente e falha com uma mensagem clara
se nenhum dos dois meios de conexão estiver configurado.

## Segurança e publicação no GitHub

- Nunca faça commit de `.env`, URI MongoDB, senha, `SECRET_KEY`, token ou
  qualquer outro segredo.
- `.gitignore` exclui `.env` e arquivos `.env.*`, mantendo
  `.env.example` versionável. Antes de commit, confirme:

  ```bash
  git check-ignore -v .env
  git status --short
  ```

- Use somente placeholders em `.env.example`; não cole nele valores reais.
- Se um segredo já foi enviado ao GitHub, **revogue/rotacione-o imediatamente**.
  Apagar o arquivo em um commit posterior não remove o segredo do histórico.
  Antes de tornar público, remova o segredo do histórico Git com um processo
  seguro de reescrita, coordene o force-push com colaboradores e confirme que
  forks, caches, logs e releases não preservam cópias. Rotacionar continua
  obrigatório mesmo depois da limpeza do histórico.
- Não reutilize a mesma `SECRET_KEY` entre desenvolvimento, testes e produção.
- Mantenha `FLASK_DEBUG=false` e use HTTPS no frontend e na API em produção.
- Restrinja CORS aos domínios realmente usados; CORS não substitui autenticação.
- Não use contas reais de pacientes em testes nem em exemplos públicos.
- A API de health verifica que o Flask responde; não é uma verificação completa
  da disponibilidade do MongoDB.

## Frontend

O frontend React está em `Callmed-react`. Ele usa `VITE_API_URL` para localizar
a API, envia o token Bearer nas rotas protegidas e oferece cadastro/login de
pacientes e médicos, matchmaking por especialidade/sintomas, verificação de
disponibilidade e agendamento. Configure a URL HTTPS do Railway como variável
de build no Netlify.

## Testes

Os testes usam um repository em memória e não conectam nem gravam no MongoDB
real. Com o ambiente virtual ativado:

```bash
python -m unittest -v test_backend
```

No PowerShell, para verificar a sintaxe dos arquivos Python:

```powershell
Get-ChildItem -Recurse -Filter *.py |
  Where-Object { $_.FullName -notmatch '\\.venv\\|__pycache__' } |
  ForEach-Object { python -m py_compile $_.FullName }
```

Execute os testes antes de abrir um pull request e depois de alterar serviços,
rotas, autenticação ou repository.

## Resolução de problemas

| Sintoma | O que verificar |
| --- | --- |
| `SECRET_KEY não definida` | Configure `SECRET_KEY` no `.env` local ou no ambiente do host e reinicie o processo. |
| O frontend Netlify chama `localhost` | Configure `VITE_API_URL` nas variáveis de ambiente do Netlify com a URL HTTPS pública do Railway, terminada em `/api`, e publique um novo deploy. |
| Erro de CORS vindo do Netlify | Configure `CORS_ORIGINS` no Railway com a origem HTTPS exata do site Netlify, sem caminho nem barra final, e redeploy/reinicie a API. |
| Não foi possível localizar `database.py` | Para produção, configure `MONGO_URI` no ambiente do host; para o modo legado, confirme `DATABASE_PROJECT_PATH` ou disponibilize o projeto de dados ao lado do backend. |
| `MONGO_URI não definida` | Configure-a no ambiente do host ou no `.env` local. Nunca a coloque no código. |
| Falha ao conectar ao MongoDB | Verifique URI, usuário/senha do banco, `DB_NAME`, regras de rede/allowlist do Atlas e acesso de saída do host. Erros TLS/SSL durante o handshake ocorrem antes da autenticação do app; confirme o cluster/URI e conectividade TLS com o Atlas. |
| `401` em rota protegida | Faça login novamente, envie `Authorization: Bearer <token>` e confirme que o token não expirou. |
| `403` | Confirme o perfil do usuário e se ele é proprietário do recurso ou administrador conforme a operação. |
| Erro de CORS no navegador | Configure `CORS_ORIGINS` com a origem exata do frontend, incluindo esquema e domínio, sem caminho de página. |
| O health responde, mas os dados não carregam | Health é liveness; verifique as configurações do MongoDB e o log do processo no host. |

## Limites conhecidos da integração

- O projeto de dados separado é opcional no deploy: o backend conecta
  diretamente ao serviço MongoDB remoto configurado em `MONGO_URI`.
- O primeiro administrador precisa ser provisionado de forma segura fora do
  cadastro público.
- O frontend precisa persistir e enviar o token Bearer para usar as rotas
  protegidas.
- `python app.py` é apenas para desenvolvimento local; produção deve usar um
  servidor WSGI.
