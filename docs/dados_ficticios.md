# Dados fictícios isolados do CallMed

Este documento descreve a base fictícia reproduzível usada apenas em
desenvolvimento, homologação e testes automatizados. Nenhum registro aqui é
real, nenhum e-mail recebe mensagens e todos os telefones/CRMs são inválidos.

## Ambiente permitido

- Backend isolado em memória: `http://127.0.0.1:5055` via `scripts/e2e_server.py`.
- Frontend local: `http://127.0.0.1:5173` com
  `VITE_API_URL=http://127.0.0.1:5055/api`.
- Seed MongoDB opcional: somente `DB_NAME=callmed_test` ou outro banco isolado,
  nunca `callmed`, `prod` ou `production`.
- `DEMO_LOGIN_ENABLED=false` no backend isolado: os logins abaixo usam
  `/api/login` normal, com e-mail e senha.

## Contas fictícias

Senha comum de desenvolvimento para todas as contas abaixo: `123456`.

Os botões de demonstração (`/api/demo-login/<role>`) tentam primeiro
`admin.qa1@callmed.test` (Helena), `medico.qa1@callmed.test` (Dr. Altemar) e
`paciente.qa1@callmed.test` (Sabrina). Se o seed ainda não tiver sido aplicado,
eles usam como fallback as contas legadas `admin@AgendaMed.com` (Helena),
`altemar@clinica.com` (Dr. Altemar) e `sabrina@AgendaMed.com` (Sabrina). Esse
fallback existe apenas para não quebrar instalações já publicadas; nenhuma conta
real é alterada.

| Perfil | Nome | E-mail | Permissões |
|---|---|---|---|
| Administradora | Helena | `admin.qa1@callmed.test` | CRUD administrativo, aprovação de profissionais, auditoria |
| Administradora | Mariana Costa | `admin.qa2@callmed.test` | Mesmo escopo da administradora 1 |
| Médico | Dr. Altemar | `medico.qa1@callmed.test` | Agenda, solicitações, pacientes, perfil profissional, notificações |
| Médica | Dra. Luiza Ferreira | `medico.qa2@callmed.test` | Mesmo escopo do médico 1 |
| Médico | Dr. Rafael Nunes | `medico.qa3@callmed.test` | Mesmo escopo do médico 1 |
| Médica | Dra. Beatriz Rocha | `medico.qa4@callmed.test` | Mesmo escopo do médico 1 |
| Paciente | Sabrina | `paciente.qa1@callmed.test` | Busca, pré-triagem, agendamentos, notificações, perfil |
| Paciente | Camila Oliveira | `paciente.qa2@callmed.test` | Mesmo escopo do paciente 1 |
| Paciente | Diego Santos | `paciente.qa3@callmed.test` | Mesmo escopo do paciente 1 |
| Paciente | Fernanda Lima | `paciente.qa4@callmed.test` | Mesmo escopo do paciente 1 |
| Paciente | Gustavo Pereira | `paciente.qa5@callmed.test` | Mesmo escopo do paciente 1 |
| Paciente | Isabela Ribeiro | `paciente.qa6@callmed.test` | Mesmo escopo do paciente 1 |

## Dados relacionados

O conjunto cria, de forma determinística:

- 3 clínicas (`Clínica Aurora`, `Clínica Boreal`, `Clínica Coral`);
- 4 especialidades ativas (`Cardiologia`, `Clínica Geral`, `Dermatologia`,
  `Ortopedia`);
- 4 médicos com agenda semanal e um bloqueio fictício;
- 6 pacientes com perfil vinculado à respectiva conta;
- 12 agendamentos cobrindo pendente, confirmado, reagendado, concluído,
  cancelado e recusado;
- notificações para pacientes e médicos, histórico de consultas e uma conversa
  de pré-triagem concluída.

Todos os registros possuem `dataOrigin: "demo"`, `demoCode` prefixado por
`DEMO-`, `demoScope: "callmed-local-demo-v1"` e `seedVersion: 1`. Esses campos
são apenas metadados de identificação: **não alteram as regras de negócio**. O
marcador `isDemo` é deliberadamente omitido de todos os registros operacionais,
pois o backend o usa para ocultar profissionais, agendamentos e notificações e
para bloquear agendamentos. Assim, os dados fictícios aparecem em buscas,
agendas, notificações e indicadores exatamente como dados reais durante os
testes.

## Execução isolada em memória

```powershell
.\.venv\Scripts\python.exe scripts\e2e_server.py
```

O script injeta um `InMemoryRepository` em `create_app`, portanto não lê
`MONGO_URI`, não conecta ao MongoDB e descarta as alterações ao encerrar.

Para listar contas e a senha fictícia sem escrever no banco:

```powershell
.\.venv\Scripts\python.exe scripts\seed_demo_agenda.py --list-accounts
```

## Seed MongoDB de teste/homologação

O seed persistente só é necessário para validar o repositório Mongo. Ele exige
flag explícita e URI de teste; nunca aponte para o banco de produção. O guard
bloqueia `ENVIRONMENT`, `ENV`, `RAILWAY_ENVIRONMENT`, `RENDER`,
`RENDER_SERVICE_ID`, nomes de banco produtivos e hosts de URI que contenham
`callmed`, `prod` ou `production`.

```powershell
$env:ALLOW_DEMO_DATA = "true"
$env:MONGO_URI = "<URI de banco isolado de teste>"
$env:DB_NAME = "callmed_test"
.\.venv\Scripts\python.exe scripts\seed_demo_agenda.py --dry-run
.\.venv\Scripts\python.exe scripts\seed_demo_agenda.py --verify
```

`--dry-run` e `--verify` são somente leitura: o primeiro mostra o plano e o
segundo valida integridade referencial e `seedVersion` sem gravar nada. O
comando sem nenhuma dessas flags cria ou atualiza somente documentos
identificados por `demoCode`. Se um ID pertencer a um registro não fictício, o
seed aborta sem sobrescrever nada.

## Limpeza segura

```powershell
.\.venv\Scripts\python.exe scripts\seed_demo_agenda.py --clean
```

A limpeza remove apenas documentos com `dataOrigin: "demo"`, `isDemo: true` ou
`demoCode` iniciado por `DEMO-` nas coleções do conjunto. Registros reais não
são excluídos. Em memória, basta reiniciar `scripts/e2e_server.py`.

## Validação automatizada

```powershell
.\.venv\Scripts\python.exe -m unittest test_demo_fixtures test_demo_journeys
```

Os testes cobrem determinismo, idempotência, preservação de registros não
fictícios, autenticação das contas acima, cadastro público, agendamento,
confirmação, notificação, conflito de horário, token expirado e acesso não
autorizado.
