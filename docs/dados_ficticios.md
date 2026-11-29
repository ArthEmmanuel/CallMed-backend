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

| Perfil | E-mail | Permissões |
|---|---|---|
| Administrador | `admin.qa1@callmed.test` | CRUD administrativo, aprovação de profissionais, auditoria |
| Administrador | `admin.qa2@callmed.test` | Mesmo escopo do administrador 1 |
| Médico | `medico.qa1@callmed.test` | Agenda, solicitações, pacientes, perfil profissional, notificações |
| Médico | `medico.qa2@callmed.test` | Mesmo escopo do médico 1 |
| Médico | `medico.qa3@callmed.test` | Mesmo escopo do médico 1 |
| Médico | `medico.qa4@callmed.test` | Mesmo escopo do médico 1 |
| Paciente | `paciente.qa1@callmed.test` | Busca, pré-triagem, agendamentos, notificações, perfil |
| Paciente | `paciente.qa2@callmed.test` | Mesmo escopo do paciente 1 |
| Paciente | `paciente.qa3@callmed.test` | Mesmo escopo do paciente 1 |
| Paciente | `paciente.qa4@callmed.test` | Mesmo escopo do paciente 1 |
| Paciente | `paciente.qa5@callmed.test` | Mesmo escopo do paciente 1 |
| Paciente | `paciente.qa6@callmed.test` | Mesmo escopo do paciente 1 |

## Dados relacionados

O conjunto cria, de forma determinística:

- 3 clínicas fictícias (`Clínica Aurora Fictícia`, `Clínica Boreal Fictícia`,
  `Clínica Coral Fictícia`);
- 4 especialidades ativas (`Cardiologia Fictícia`, `Clínica Geral Fictícia`,
  `Dermatologia Fictícia`, `Ortopedia Fictícia`);
- 4 médicos com agenda semanal e um bloqueio fictício;
- 6 pacientes com perfil vinculado à respectiva conta;
- 12 agendamentos cobrindo pendente, confirmado, reagendado, concluído,
  cancelado e recusado;
- notificações para pacientes e médicos, histórico de consultas e uma conversa
  de pré-triagem concluída.

Todos os registros possuem `dataOrigin: "demo"`, `demoCode` prefixado por
`DEMO-`, `demoScope: "callmed-local-demo-v1"` e `seedVersion: 1`. O marcador
`isDemo` é deliberadamente omitido dos profissionais para que as regras de
negócio permitam agendamentos e buscas durante os testes; a identificação dos
registros fictícios é feita pelos demais campos.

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
flag explícita e URI de teste; nunca aponte para o banco de produção.

```powershell
$env:ALLOW_DEMO_DATA = "true"
$env:MONGO_URI = "<URI de banco isolado de teste>"
$env:DB_NAME = "callmed_test"
.\.venv\Scripts\python.exe scripts\seed_demo_agenda.py --dry-run
.\.venv\Scripts\python.exe scripts\seed_demo_agenda.py --verify
```

O comando sem `--dry-run` cria ou atualiza somente documentos identificados por
`demoCode`. Se um ID pertencer a um registro não fictício, o seed aborta sem
sobrescrever nada.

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
