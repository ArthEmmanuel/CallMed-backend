# QUALITY_AND_TEST_REPORT

## Última execução (real, não declarado)
- Backend: **`python -m unittest discover -s . -p "test_*.py"` → Ran 183, OK**.
- Verificação de sintaxe Python executada sobre os módulos principais.
- Frontend: **`npm test` → 18 testes aprovados, 0 falhas**.
- Frontend: **`npm run build` → build de produção aprovado**.
- Playwright: **`npm run test:e2e` → paciente, médico, administrador, filtros, acessibilidade e responsividade aprovados**.
- Seed: **dry-run aprovado**, plano com 30 profissionais, 10 clínicas, 16 especialidades, 84 disponibilidades futuras e 24 agendamentos demonstrativos.
- Limite conhecido: não houve conexão efetiva com MongoDB Atlas ou banco compartilhado neste ambiente.
- **seed 2×**; `--dry-run`. 

## Cobertura obrigatória
**Demo**: contagens `counts()` 30/10/16/53/33/84+24 agendamentos+notif; `is_demo`; idempotência; `_is_real`; `not overwrite real`. 
**Matchmaking**: A/B/C/D/E + scenarios; `modalidade`; `_compatibility`; `pontuacao/criterios/nota`; `_validated_specialty_name`; `Especialidade Inventada→404`; `modality inválida→400`; inactive; no fabricate; paginação; `sort`; `_scenario`. 
**Modalidades**: `ModalityCanonicalization`,`ProfessionalModalityPersistence`,`MatchmakingModality`,`SchedulingModality`; `test_demo_dataset`. 
**Agendamento**: `_slot_context`,`_scheduled_slots`,`_schedule_entries`,`_validate_agenda`,`_validate_agenda_preserves_appointments`,`_linked_clinic_ids`,`_doctor_offers`,`_slot_lock_keys`,`DuplicateKeyError`,`_authorize`,`reschedule`,`status`,`cancel`,`concluir`,`_validate_date_and_time`,`is_slot_available`,`_is_blocked`,`clientRequestId`,`isDemo`. `400/409/404`. 
**Consultas**: `get_calendar`,`STATUS_META`,`modality`,`status`,`_normalize`,`_emit`,`save_block`,`delete_block`,`include_demo`,`isDemo`. 
**Dashboard**: `directoryLoading→…`,`error→—`,not0,`doctors.length`,`clinics.length`,`specialties.length`,`appointments.length`,`greetingName`,`_dedup`,`isDemo` counts,`no hardcode`,`CSS`,`@media`. 
**Segurança**: `token_required`,`_authorize`,`is_admin`,`owns_profile`,`sanitize_user`,`_apply_updates`,`_is_real`,`.env`,`DEMO`,`_emit skip`,`production`. 

## Regressão
não teste desativado; `callmed-django` separado; `build_demo_fixtures` legado; `test_demo_fixtures assertNotIn isDemo` (legado `build_demo_fixtures`, não `build_demo_dataset`). 

## Não executado (honesto)
**Sem `mongod`/Mongo Atlas/produção real** (persistência validada com `InMemoryRepository`, mocks do `MongoRepository` e seed isolada; não houve gravação em produção).
O Playwright validou navegador real em modo headless; não houve screenshots persistidos nem execução de CI externo.

## Auditoria do contador publicado
- API pública `/api/medicos`: 0 registros.
- API pública `/api/clinicas`: 1 registro.
- API pública `/catalogo/especialidades`: 27 registros.
- O banco de dados compartilhado configurado contém 9 médicos ativos.
- Antes da correção, todos eram removidos pela heurística `is_hidden_professional`.
- Após a correção, o endpoint local contra esse banco retorna 9 médicos, todos demonstrativos e não verificados.
- Após o deploy publicado, `/api/medicos` passou de 0 para 9 registros.
- Resultado testado: 186 testes backend aprovados, 18 testes frontend aprovados e build de produção aprovado.
- Um verificador somente leitura foi criado em `scripts/verify_public_api.py`.
- Railway: projeto `callmed`, ambiente `production`, serviço `CallMed-backend`, online.
- Mongo via Railway: banco `callmed`, 9 médicos ativos, 9 usuários médicos, 1 clínica, 27 especialidades e 9 agendamentos.
- Coleção `disponibilidades` ausente; diagnóstico retornou schema válido para as coleções existentes.
