# Modalidades, matchmaking e base demonstrativa CallMed

## Modalidades canônicas

Fonte única de verdade: `services/modality.py` (espelhada no frontend em
`src/utils/modality.js`). Mesmos valores em **todas** as camadas — banco,
modelos, API, serviços, filtros, matchmaking, agendamento e interface:

- `PRESENCIAL` — atendimento físico em clínica/consultório/estabelecimento.
- `ONLINE` — atendimento remoto (teleconsulta).

Um profissional pode oferecer **somente PRESENCIAL**, **somente ONLINE** ou
**ambos**. Estrutura persistida:

```json
{ "modalidades": ["PRESENCIAL", "ONLINE"], "modalidade": ["PRESENCIAL", "ONLINE"] }
```

`modalidades` é a lista canônica; `modalidade` é alias legado mantido
consistente. Valores legados são normalizados explicitamente: `online`/`ONLINE`,
`presencial`, `remoto`, `virtual`, `teleconsulta`, `telemedicina`, `a_distancia`,
`in_person`, etc. → canônico; valores desconhecidos são rejeitados (400). **Não
há divergência silenciosa.** Cadastro legado sem modalidade é tratado como
`PRESENCIAL` (nunca inventa online). A ausência de clínica física **não**
exclui profissional `ONLINE` nem campos opcionais ausentes.

### Cadastro

`POST/PUT /api/medicos`, `PUT /api/profissional/perfil` e
`ProfessionalAvailabilityPanel` aceitam `modalidades`/`modalidade`. Persistido.
Retornado no perfil, `/api/medicos`, matchmaking.

### Busca / matchmaking

`POST /api/matchmaking` (`/api/triagem`) com `modalidade: "PRESENCIAL"|"ONLINE"`
(todos = omitir / `todas`; alias + case normalizados). **Filtro obrigatório
aplicado ANTES da pontuação**; profissional incompatível nunca ultrapassa outro.
`modality` `ONLINE` não exige clínica.

### Agendamento

`POST /api/agendamentos` aceita `modalidade`. Validado contra as modalidades do
profissional (409 se não oferecida; 400 se inválida). Persistido canônico.

- **PRESENCIAL**: clínica/unidade exigida quando há clínica vinculada; clínica
  informada deve estar vinculada ao profissional; horários presenciais;
  localização correspondente.
- **ONLINE**: não exige clínica física; horários online; atendimento remoto.
- Conflito de agenda → 409. Horário sem agenda → 400. Modalidade indisponível →
  conflito informado.

`GET /api/medicos/<id>/disponibilidade` aceita `modalidade`. Horários só
futuros; sem sobreposição; `disponivel` recalculado. `GET /api/agenda/calendario`
filtra `modalidade` canônica.

## Matchmaking

`MatchmakingService.MATCH_WEIGHTS` (ajustável via `weights=`). Padrão sugerido:

| Critério | Peso |
|---|---:|
| Especialidade | 35 |
| Modalidade | 25 |
| Localização | 20 |
| Disponibilidade | 10 |
| Preferências adicionais | 10 |

Extras ajustáveis: `necessidade`, `perfil_profissional`, `proximidade`,
`preferencia_genero`. Critérios sem dados são excluídos e os pesos restantes
renormalizados. **Filtros obrigatórios antes da pontuação.** Saída explicável:
`compatibilidade.pontuacao`, `criterios`, `criterios_nao_verificados`,
`pesos_normalizados`, `nota`. **Não diagnostica, não declara superioridade
clínica, não inventa especialidades, não usa dados médicos sensíveis ocultos.**
Determinístico (desempate por nome/id/distância; sem aleatoriedade). Resultado
vazio → lista vazia (nunca preenchido com registros artificiais). Paginação:
`pagina`, `por_pagina`, `total`, `total_paginas`, `ordenacao`. Pesquisa textual
case/acento/espaço-insensível sobre nome/especialidade/clínica/descrição/
localização. Ordenação `relevance`/`nome`. Filtros `especialidade`, `medico`,
`clinica`, `clinicaId`, `localizacao`, `modalidade`, `periodo`, `data`, `hora`,
`bairro`, `latitude`/`longitude`/`raioKm`, `generoProfissional`/
`generoObrigatorio`, `pagina`/`porPagina`, `ordenacao`. Só profissionais
`status=ativo` + especialidade válida + id; opcionais ausentes não excluem.
Somente `ONLINE` nunca candidato a `PRESENCIAL`.

## Base demonstrativa

`services/demo_dataset.py::build_demo_dataset` + `scripts/seed_demo_data.py`.

```powershell
# verifica ambiente + plano, sem escrever
.\.venv\Scripts\python.exe scripts\seed_demo_data.py --dry-run

# aplica (habilitação explícita; nunca automático no startup)
$env:ENABLE_DEMO_DATA = "true"            # alias: ALLOW_DEMO_DATA
$env:MONGO_URI = "<MongoDB isolado>"
$env:DB_NAME = "callmed_test"
.\.venv\Scripts\python.exe scripts\seed_demo_data.py

# verifica integridade, sem escrever
.\.venv\Scripts\python.exe scripts\seed_demo_data.py --verify
```

Contagens (base vazia): **30 profissionais, 10 clínicas, 16 especialidades,
≥45 grades de disponibilidade, ≥25 combinações profissional-clínica, ≥60
disponibilidades futuras**. Modalidades: somente presencial / somente online /
ambos. Especialidades compatíveis (clínica geral/medicina de família + 14
especialidades médicas). Geografia PE (Recife/Olinda/Jaboatão/Paulista/
Camaragibe/São Lourenço da Mata) com cidade/bairro; **sem coordenadas precisas
fingidas; sem endereço de estabelecimento real**. Profissionais `ONLINE` podem
não ter clínica. Disponibilidades futuras variadas, sem passado, sem
sobreposição. `PRESENCIAL` só em clínicas vinculadas.

### Idempotência e segurança

Upsert por `demoCode` estável; cria ausentes; atualiza demo controlado; **nunca
sobrescreve registro real**; **nunca duplica**; **nunca apaga**; **nunca toca
usuários/agendamentos reais**; transacional (melhor-esforço); operações seguras.
**Não roda automaticamente no startup.**

### Controle de ambiente (`ENABLE_DEMO_DATA`)

- desenvolvimento: permitido; staging/homologação: permitido;
- produção real: desativado; ambiente público de demonstração exige
  `ENABLE_DEMO_DATA=true` explícito;
- `--dry-run`/`--verify` só leitura.

### Separação demo × real & transparência

Todo registro fictício: `is_demo=true` + `isDemo=true` + `origem="demo"` +
`dataOrigin="demo"` + `demoCode` + `perfilDemonstrativo=true`. `crmValidado=false`
+ `verificado=false`; **nunca tratado como verificado**; `crm` fictício inválido
(`DEMO-REG-XXXX`); **sem CPF/CNPJ/CRM real; sem telefone pessoal; sem e-mail
real; sem foto de pessoa real (avatar com iniciais); sem endereço de unidade
real; avaliações fictícias marcadas; sem notificação real; agendamento
demonstrativo marcado; não se confirma consulta real**. Frontend exibe
**“Perfil demonstrativo”** + aviso geral de dados fictícios. Profissional
demonstrativo **continua pesquisável e utilizável no matchmaking** (não é
ocultado), mas não é “verificado”. Registros suspeitos sem marcação explícita
continuam ocultados. CRM não validado não é exposto. Dados reais separados.
LGPD: só dados necessários p/ busca/matchmaking; nada médico sensível em
URLs/logs/erros.
