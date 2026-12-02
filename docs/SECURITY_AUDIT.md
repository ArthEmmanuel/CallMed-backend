# SECURITY_AUDIT

## Não publicado
`.env`,`token`,`senha`,`SECRET_KEY`,`MONGO_URI`,`apikey`,`BEGIN PRIVATE KEY`,`_id`(remove `_serialize`),`senha`(`sanitize_user`),`password`,`passwordHash`,`token`, CPF/CNPJ/CRM real, dado pessoal real, dado médico real, dump Mongo, `.venv`,`node_modules`,`dist`,`__pycache__`,`400`,`test_startup.py`(scratch não commitado),`screen.webm`,`docs/videos/.capture`. `.gitignore`. `.env.example`. `git diff --cached` scan. `credential.helper`. `ls-remote`. no `--force`,`reset --hard`,`clean`,`push --force`,no drop. 

## Auth/autorização
`AuthService` itsdangerous `URLSafeTimedSerializer`,`token_required`,`admin_required`,`user_from_token`,`_parse_id`,`owns_profile`,`_authorize`,`_authorize_appointment`,`_authorize_related`,`_authorize_record`,`is_admin`,`user_role`,`_apply_updates` protected (`id/_id/usuarioId/senha/tipo/...`,`crmValidado`,`status`,`crm`,`especialidade(s)`,`isDemo/is_demo/dataOrigin`,`origem`,`alteracoesPendentes`...),`_validate_profile`,`_validate_specialties`,`_validate_clinics`,`EMAIL`,`hmac`,`_is_password_hash`,`generate_password_hash`. 

## Demo não verificado + separado
`isDemo`/`is_demo`/`origem=demo`/`dataOrigin=demo`,`crmValidado=false`,`verificado=false`,`crm=DEMO-REG`,`@demo.callmed.test`,`(00)`,`DEMO-REG`,`Paciente Demonstrativo`,**nunca tratado como verificado**,`crmValidado` bloqueado p/ demo,`crm` strip,`is_hidden` não esconde explicitamente-demo mas suspeito-sem-marcação ocultado,`_is_real` seed não sobrescreve,`_emit_appointment_notifications` skip real + `_ensure_professional_reminders` skip,`_emit`... **não confirma consulta real**,`ENABLE_DEMO_DATA=false` prod. **não mistura paciente real com demo; paciente demo `demo-paciente-001`.** 

## CORS/LGPD
`CORS_ORIGINS`,`sanitize`,`_apply`,`_authorize`,`get_calendar role`,`pacienteNome`,`_validated_crm`,`_public_profile` allowed,**sem dado médico sensível em URL/log/erro**,**sem dado pessoal real**,`_scenario`. 

## Resultado da revisão atual
- Endpoints públicos de médicos e clínicas permitem diretório público, mas continuam retornando somente registros ativos.
- Criação e alteração de clínicas permanecem protegidas por autenticação e autorização administrativa.
- Nenhum arquivo `.env`, dump ou credencial foi incluído nos commits desta missão.
- `.gitignore` protege `.env`, `.env.*`, caches, ambientes virtuais e diretórios de build.

## `is_demo_professional` vs `_emit`... 
`is_demo_professional` `isDemo`+`origem`+`dataOrigin`+`crm`...`@example`,`is_explicitly_demo`,`is_hidden`. `_emit`... `isDemo`. 

## `400`,`test_startup`,`.env`,`mongo`. `CalledProcessError`. 
`.gitignore`. `_is_real`. seed `production`. `ALLOW_DEMO_DATA`. `ENABLE_DEMO_DATA`. `RENDER`. `MONGO_URI`. 
