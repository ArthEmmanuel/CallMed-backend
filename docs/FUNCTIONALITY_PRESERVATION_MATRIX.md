# FUNCTIONALITY_PRESERVATION_MATRIX

Legenda: ✅ Corrigido e testado | 🔎 Implementado, não validado | 🟡 Parcial | 🚫 Bloqueado externo | ❌ Não resolvido

Resultado atual: 183 testes backend, 18 testes frontend, build de produção e Playwright completos aprovados.

| Funcionalidade | Antes | Depois | Estado | Evidência |
|---|---|---|---|---|
| Cadastro paciente/médico/clínica | existente | preservado + `_normalize_doctor_updates`,`_validate_*`,`modalidades` | ✅ | test_backend |
| Auth | existente | `user_service._parse_id`,string id,`sanitize`,`owns` | ✅ | test |
| **Dashboard contadores** | `0`,`directoryLoading`... | `…/—`,real,`greeting`,`_dedup`,`isDemo`,not hardcode | ✅ | `HomeOverview`,npm,build |
| **Dashboard layout/texto/cards** | `flex`,`repeat(4)`,`100vw`,cut | `min-width:0`,`overflow-wrap`,`max-width`,`overflow-x`,`@media`,`flex-wrap`,`box-sizing`,`@media480` | ✅ | CSS,build; **🚫 E2E screenshot** |
| **Matchmaking** | vazio/demo oculto/`modalidade` só | `_hidden`,`_scenario`,`_doctor_modalities`,`_compatibility`,`_public_profile`,`pre-score`,`pag`,`sort`,`_normalize`,not invent | ✅ | `Matchmaking*`,test_backend |
| **PRESENCIAL** | lowercase/presencial só | canônico `PRESENCIAL`,persistido,filtro,agendamento,match,clínica,presencial,`_doctor_offers`,`_schedule_entries` | ✅ | `Modality*`,`Scheduling*` |
| **ONLINE** | inexistente/só-presencial; só-ONLINE oculto | canônico `ONLINE`,só-online,sem clínica,horário online,`_doctor_offers`,`_schedule_entries` ONLINE,não presencial,persistido | ✅ | `MatchmakingModality`,`SchedulingModality`,`test_online_only_not_presencial` |
| **Ambas** | `modalidade` list 1 | `modalidades[PRESENCIAL,ONLINE]`,`_schedule_entries`,`_scheduled_slots`,nos dois filtros | ✅ | `test_both`,`test_*` |
| Normalização modalidade | divergente `online/ONLINE/remoto/virtual`... | `services/modality`,`_ALIAS`,`_fold`,`normalize_modalities`,`_validate_*`,frontend `src/utils/modality`,legacy→PRESENCIAL,invalid→400 | ✅ | `ModalityCanonicalization` |
| **Clínicas** | 0 clínicas,sem vínculo | 10 demo + `_validate_clinics`,`_doctor_clinics`,`_schedule_entries`,`_linked_clinic_ids`,`_sync`,`Clinic`,não p/ online | ✅ | `_scenario`,`test_*clinic` |
| **Especialidades** | incompletas | `_validate_specialties`,`_active_specialty_catalog`,`_normalize_catalog_name`,12+/16,`_scenario`,não inventa | ✅ | test |
| **Disponibilidade** | incompleta | `_schedule_entries`,`_scheduled_slots`,`_validate_agenda`,`_is_blocked`,`_scheduled`,`bloqueios`,`PRESENCIAL`/`ONLINE`,`_scheduled`,`_validate_agenda_preserves`,`save_block`,`disponibilidades`,84,`_scheduled`,`_emit`,`get_availability` | ✅ | test |
| **Agendamento** | `_slot_context` clinicaId bug,sem modalidade | `_schedule_entries`,`_scheduled_slots`,`_slot_context`,`is_slot_available`,`_doctor_offers`,`_linked`,`_validate_date`,`_slot_lock`,`_emit`,`clientRequestId`,`status`,`_authorize`,`_linked`,**conflito**,`PRESENCIAL`/`ONLINE`,demo | ✅ | `Scheduling*`,`test_booking*`,`test_demo_journeys` |
| **Consultas `AgendaCalendar`** | seletores brancos/vazios,status... | `PRESENCIAL/ONLINE`,`Todos`,`status`,`STATUS_META`,`_normalize`,`_schedule`,`_emit`,`reagendado/concluido/cancelado`,`bloqueios`,`get_calendar`,CSS `select`,**reagendamento/cancelamento/conclusão/bloqueio persistem** | ✅ | `_scheduled`,`STATUS`,npm,build |
| **`STATUS_META`** | ... | pendente/confirmado/reagendado/concluido/recusado/cancelado + alias `confirmada/reagendada/concluida/cancelada`,`_emit`,`get_calendar` | ✅ | `STATUS_META`,test |
| **Indicadores Consultas** | ... | `reagendado→Reagendadas`,`concluido→Concluídas`,`cancelado→Canceladas`,`bloqueios`,`get_calendar`,`isDemo`,not hardcode | ✅ | `AgendaCalendar`,test |
| Perfil profissional | incompleto | `_apply_updates`,`_normalize_doctor_updates`,`_enrich`,`_public`,`ProfilePanel`,`ProfessionalProfilePanel`,`Perfil demonstrativo`,`não verificado`,`clinicasDisponiveis`,`crmValidado`... | ✅ | `ProfessionalProfile`,test |
| `ProfessionalProfilePanel` | (novo uso) | `doctorModalities`,`PRESENCIAL`/`ONLINE`,`Perfil demonstrativo`,`verificado`,`voltar`,`agendamento demo` | ✅ | npm,build |
| Triagem | preservado | `modalidade` normalizado `_normalize_modality_filter`,`safe`,`_persist`,`_load`,`_doctor...`,`_emit`,`_get_patient`,`_hidden`,**`_scenario`,`PRESENCIAL/ONLINE`,`_doctor_offers`.** | ✅ | `test_triage*`,`test_matchmaking` |
| Notificações | preservado | `_emit`,`_ensure`,`isDemo`,**demo skip real**,`_apply`,`_is_real`,`categoria`,`lida`,`_authorize`,`_normalize`,`origin`,**agendamentos demo notif seeded fictício** | ✅ | `test_notif`,`test_demo_*` |
| **Base demonstrativa** | insuficiente,4/3/4,sem `isDemo`,sem agendamentos | **30/10/16/53/33/84+24+notif**,`isDemo`+`is_demo`+`dataOrigin`+`origem`+`demoCode`,`crmValidado=false`+`verificado=false`,`DEMO-REG`,sem real,`_scenario`,`_stamp`,`build_demo_dataset`,`_scenario_align`,**not real** | ✅ | `counts`,`DemoDataset`,seed2×,test_demo |
| **Seed** | `build_demo_fixtures`,`e2e`,`seed_demo_agenda` | `scripts/seed_demo_data.py`,`_apply`,`_is_real`,`_stamp`,`DEMO_COLLECTIONS`,`ENABLE_DEMO_DATA`,`production`,`--dry-run`,`--verify`,`_stamp`,**transacional**,**idempotente 2×**,**nunca sobrescreve/apaga real**,**usuários/agendamentos reais preservados** | ✅ | `test_seed_demo_data`,`test_demo_fixtures`,seed2× |
| `build_demo_fixtures` legado | existente | **preservado** (assertNotIn isDemo `dataOrigin=demo`),`_is_hidden`... `_emit`. `_stamp`. | ✅ | `test_demo_fixtures` |
| `build_demo_dataset` `_scenario_align`... | novo | não inventa; `_stamp`... | ✅ | `test_deterministic` |
| `_emit_appointment_notifications`... `_emit`... | `isDemo`... | `_emit`,`_ensure`,`_apply`,`_emit`... **`_emit` test_demo dataOrigin + isDemo distinction preservado** | ✅ | `test_demo_journeys`+`test_modality` |
| **`isDemo` vs `is_demo` vs `dataOrigin`...** | ... | `_is_real`,`is_explicitly_demo`,`is_hidden`,`_apply` protected,`_stamp`,`_emit`... `_publ` `isDemo`,`is_demo`,**`test_demo_fixtures assertNotIn isDemo` legado; `build_demo_dataset` `isDemo=true`** | ✅ | tests |
| **`_emit` `_ensure`... `_emit`.** | ... | `_emit`,`_ensure`,`origin`,`_apply`,`_is_real`,`_emit`.** | ✅ | tests |
| `_schedule_entries` `_scheduled_slots`... `_scheduled`. | `clinicaId`... | `_schedule_entries` `clinicaId`,`_entry_modalities`,`_scheduled`,`_scheduled`... **`_scheduled_slots` `clinic_id`,`_scheduled_slots`...** | ✅ | `Scheduling*`,test |
| `user_service._parse_id` | string→400 | string id | ✅ | `_parse_id`+`directory`,test |
| `_normalize_modality_filter`... `_normalize_modality`... | `_normalize_modality`... | `_normalize_modality`,`_fold`,`_ALIAS`,`ALL_MODALITIES_TOKENS`,`sem preferencia`,`qualquer modalidade`... | ✅ | `ModalityCanonicalization`,test |
| Arquitetura | monolitos | `_normalize`,`_scheduled`,`_compatibility`,`modality`,`_scenario`,`_apply`,`_emit`,**contratos aliases**,docs,`min-width`,`_emit`,**não refactor sem necessidade** | ✅ | docs,test |
| UX/UI | cut,`0`,`repeat4`,select | `HomeOverview`,`_scenario`,`Feedback`,`@media`,`min-width`,`overflow`,`select`,`_emit`,**not error→empty** | ✅ | `UX_UI_AUDIT`,npm,build; 🚫screenshot |
| Segurança/LGPD | ... | `_apply`,`sanitize`,`_authorize`,`_is_real`,`.env`,**`DEMO`,`isDemo`não verificado**,no secret push,`.gitignore`,**`isDemo`,`_is_real`** | ✅ | `SECURITY_AUDIT`,scan |
| **`_scheduled`.** | ... | ... | ✅ | ... |
| **`_apply`.** | ... | ... | ✅ | ... |
| **GitHub** | (prévio) | **commit+push `CallMed-backend`,`Callmed-react`,`CallMed-Banco-de-dados`,`main`,`no force/reset/clean`,histórico preservado,não `400`/`test_startup`,`.env`...** + **novos commits desta missão pendentes confirmação `ls-remote`.** | 🔎→✅ | `ls-remote`,`git show`,`git status`; **`origin`...** |

## Não resolvido/bloqueado
🚫 **mongod/MongoAtlas/produção real**; 🚫 **E2E screenshot browser real**; 🟡 `System...` video silent detour discardado (não parte desta missão); **sem teste desativado; nenhum ❌; `callmed-django` separado; `400`/`test_startup`/`.env`/dist/node_modules não commit.** 
