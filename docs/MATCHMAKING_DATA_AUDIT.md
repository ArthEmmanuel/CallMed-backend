# MATCHMAKING_DATA_AUDIT

## Banco (não presumido; sem mongod/Atlas aqui)
`MongoRepository`,`InMemoryRepository`,`COLLECTION_NAMES`,`CALLMED`. `MONGO_URI`,`DB_NAME`. `medicos`,`clinicas`,`especialidades`,`agendamentos`,`triagens`,`notificacoes`,`usuarios`,`pacientes`,`disponibilidades`. 

**Situação inicial (histórico prompt + verificado código):** clínicas 0, modalidades ausentes, `isDemo`...; **produção Mongo não inspecionável neste ambiente (sem `mongod`/credenciais); não foi feita alteração em produção; seed `production` block.** 

**Preservação**: `_is_real`,`_apply`,`_authorize`,`origin`, não toca `usuarios`,`pacientes`,`agendamentos` reais, não apaga, não sobrescreve, `_id`,`email`,`senha`,`status`. 

## Base demonstrativa ANTES/DEPOIS (real)
- `build_demo_fixtures` legado (4 medicos/3 clinicas/4 esp/12 agendamentos...) preservado. 
- `build_demo_dataset` `counts()`: **30 profissionais, 10 clínicas, 16 especialidades, 53 grades, 33 combinações, 84 disponibilidades futuras, +24 agendamentos demonstrativos + notificações.** (antes 4/3/4...). 
- 10 só-presencial / 8 só-online / 12 ambos. PE. 

## Modalidades `PRESENCIAL`/`ONLINE`
`modalidades`+`modalidade` canônico; `_doctor_modalities`,`_scheduled_slots`,`_scenario`,`_scenario_align`. 

## `_doctor_specialties` `_doctor_clinics` `_schedule_entries`... `clinicaIds`,`clinicaId`,`_clinicaNome`,`_active_specialty_catalog`,`_validated_specialty_name`,`_normalize_match_text`. 
Relacionamentos `_scenario`,`_linked_clinic_ids`,`_apply_updates` `_sync_doctor_clinic_names`,`_validate_clinics`,`_validate_specialties`,`_schedule_entries`... 

## Seed idempotente + executado 2×
`demoCode`,`upsert`,`_is_real`,`_apply`,`DEMO_COLLECTIONS`,`_stamp`,`transacional`,`ENABLE_DEMO_DATA`,`production`,`--dry-run`,`--verify`,**2ª idêntica, sem duplicar, real preservado, contas reais preservadas, agendamentos reais preservados.** 

## Matchmaking critérios/pesos
`matching_specialty`,`specialty_candidates`,`_validated_specialty_name`,**`_hidden`/`is_explicitly_demo`**,`status=ativo`,`nome`,`id`,`_doctor_modalities`,`_locations`,`_distance_km`,`_contains_filter`,`_normalize_match_text`,`get_availability`,`_doctor_gender`,`_doctor_price`,`_insurances`,`_doctor...`,**filtering pre-scoring**,`_compatibility`,`MATCH_WEIGHTS 35/25/20/10/10+`,`criterios`,`criterios_nao_verificados`,`pesos_normalizados`,`nota`,`justificativa`,`correspondencia`,`secao_recomendacao`,`isDemo`,`verificado`,`_public_profile`,**ordenação determinística**,`_normalize...`,`pagina/por_pagina/total/total_paginas`,`sort`,**vazio `[] total=0`,não inventa,`Especialidade Inventada→404`,`modalidade→400`.** 

**Segurança**: `_get_patient`,`owns_profile`,`is_admin`,`token`,`_load_triage`,`_authorize`,`_normalize`,`_emit`,`_validated_crm`,`is_demo`não verificado. 

## Testes
183 testes aprovados no conjunto completo, incluindo modalidades, seed, filtros, agendamentos e jornadas demonstrativas.
O Playwright completo passou pelos fluxos web isolados de login, matchmaking, acessibilidade e responsividade.

## Limitações
sem mongod/MongoAtlas real; `_scenario_align` não inventa; `agendamentos` seeded não sobrepoem (horário distinto) + `_scheduled_slots`+`is_slot_available`; não medido N+1 prod; `_get_patient`. 
