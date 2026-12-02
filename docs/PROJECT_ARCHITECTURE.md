# PROJECT_ARCHITECTURE

## Repositórios (3, não presumido)
1. `CallMed-backend` Flask + PyMongo. `app.py` `create_app`, `controllers`, `services`, `repositories`, `models`, `routes`, `scripts`, `config`, `auth`. `origin ArthEmmanuel/CallMed-backend`, `main`.
2. `Callmed-react` React19+Vite+Expo. `src`, `app`, `api.js`, `services`, `components`, `hooks`, `styles.css`, `App/CarePortal`. `origin ArthEmmanuel/Callmed-react`, `main`.
3. `CallMed-Banco-de-dados` `database.py` Mongo + `disponibilidades`, `CallMed-Banco-de-dados`. `origin Iury-Gabriel1/...`, `main`. `callmed-django/Arthur` separado não ativo.

## Fluxo
`React CarePortal/MatchmakingPanel/AgendaCalendar/HomeOverview/ProfessionalProfilePanel`→`src/services/*`+`apiRequest`(`VITE_API_URL`,`callmed_token`,`CORS`,`API_*`)→`/api`→`routes` `token_required`→`controllers`→`services` (`DirectoryService`,`MatchmakingService`,`AppointmentService`,`UserService`,`NotificationService`,`TriageService`,`AuthService`)→`repositories`(`MongoRepository`/`InMemoryRepository`,`COLLECTION_NAMES`)→Mongo→`normalize_*`→`_serialize`. 

## Coleções
`usuarios`,`pacientes`,`medicos`,`clinicas`,`especialidades`,`agendamentos`,`triagens`,`notificacoes`,`logs`,`configuracoes`,`configuracoes_usuario`,**`disponibilidades`**,`historico`. 

## Modalidade
`services/modality.py` canônico `PRESENCIAL`/`ONLINE`,`doctor_modalities`,`doctor_offers`,`normalize_modality`,`normalize_modalities`,`normalize_modality_filter`; `_normalize_doctor_updates`,`_validate_agenda`,`_scheduled_slots`,`_entry_modalities`,`_doctor_offers`,`get_calendar`,`save_appointment`,`matchmaking`,`_public_profile`,`src/utils/modality.js`. 

## Matchmaking
`_get_patient`,`_active_specialty_catalog`,`_doctor_specialties`,`_doctor_clinics`,`_scheduled_slots`,`get_availability`, filtering pre-score,`_compatibility`,`MATCH_WEIGHTS`,`_normalize_match_text`,`_contains_filter`,`_validated_specialty_name`,`_doctor_modalities`,`_locations`,`_distance_km`,`_public_profile`,`_persist_triage_search`, `page/page_size/sort`,`mode`,`_hidden`. 

## Demo
`isDemo`+`is_demo`+`dataOrigin=demo`+`origem=demo`+`demoCode`,`crmValidado=false`,`verificado=false`,`DEMO-REG`,`@demo.callmed.test`,`(00)`,`PRESENCIAL/ONLINE`,`build_demo_dataset`,`seed_demo_data`,`ENABLE_DEMO_DATA`,`_is_real`,`_emit` skip,`_is_hidden` not hide explicitly-demo, suspicious-not-marked hidden, not verified. `is_demo`. 

## Contratos preservados + novos
existing `/api/medicos`,`/api/clinicas`,`/api/especialidades`,`/api/matchmaking`,`/api/triagem`,`/api/medicos/<id>/disponibilidade`,`/api/agendamentos`,`/api/agenda/calendario`,`/api/profissional/perfil`,`/api/notificacoes`,`/api/triagem/conversas`,... aliases `q`,`specialty`,`modality`,`city`,`neighborhood`,`clinic`,`available_date`,`price_min/max`,`insurance`,`page`,`page_size`,`sort`,`ordenacao`,`pagina`,`porPagina`,`modalidade`. `ServicesError`. 

## Refatoração
aditiva; `min-width:0`,`overflow-wrap`,`max-width`,`overflow-x`,`@media`,`flex`,`grid`; `directoryLoading`/`—` não 0; `greetingName` `user`. 

## Segurança
`.env`,`is_demo` não verificado,`_apply_updates` protected,`sanitize_user`,`_authorize`,`production` seed-block, sem `force`/`reset --hard`/`clean`,`.gitignore`. 

## Correção de integração atual
Os diretórios públicos agora estão separados da escrita: `GET /api/medicos` e `GET /api/clinicas` não exigem token, enquanto criação e administração continuam protegidas.
O matchmaking tradicional não exige filtros obrigatórios e a busca vazia devolve profissionais ativos elegíveis.

## Evidência de produção em 2 de dezembro de 2026
O endpoint publicado respondeu `[]` em `GET /api/medicos`, embora `GET /api/clinicas`
retornasse uma clínica ativa e o catálogo retornasse 27 especialidades.
Isso confirma ausência de médicos na coleção consultada pela API publicada naquele
momento, não uma perda apenas visual no React. Nenhum dado foi inventado no frontend.
