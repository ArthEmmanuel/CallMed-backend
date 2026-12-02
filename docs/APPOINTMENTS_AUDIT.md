# APPOINTMENTS_AUDIT

## `save_appointment`
`pacienteId/medicoId`,`data`,`hora`,`_validate_date_and_time`,`_parse_date`,`_find_related`,`_authorize`,`_authorize_related`,`_schedule_entries`,`_scheduled_slots`,`_slot_context`,`_is_blocked`,`is_slot_available`,`_slot_lock_keys`,`slotKey/slotLocks`,`DuplicateKeyError`,`INACTIVE_APPOINTMENT_STATUSES`,`status`,`slotAtivo`,`duracaoMinutos`,`_emit_appointment_notifications`,`clientRequestId`,`triagemId`,`_record_admin_audit`,`reschedule`,`historicoReagendamentos`,`motivo*`,`historico`. 

**Modalidade**: `_normalize_modality`,`_doctor_offers`,`DEFAULT_MODALIDADE=PRESENCIAL`,`PRESENCIAL`/`ONLINE`,invalid→400,not offered→409,`_linked_clinic_ids`,`clinicaId` linked + `_find_related`,`clinicaId` removed online,`actual_clinic_id`,`_slot_context(...,modality=)`,`_scheduled_slots(...,modality=)`,`_entry_modalities`,`_validate_agenda`,`PRESENCIAL` clinic / `ONLINE` no physical,`is_slot_available(...,modality=)`,`modalidade` persistido canônico. 

## Disponibilidade `_scheduled_slots` `_schedule_entries` `_is_blocked`
`duracaoConsultaMinutos`,`horariosSemana`,`horariosPorDia`,`diasSemana`,`porClinica`,`agendas`,`bloqueios`,`fusoHorario`,`ZoneInfo`,`_minute_of_day`,`is_future`,`_parse_date`,`_validate_agenda`,`_validate_agenda_preserves_appointments`,`save_block`,`delete_block`,`_emit`,**`modalidade` per-entry herda profissional**,`_entry_modalities`,`ONLINE` sem clínica keep,**`_schedule_entries` `clinicaId` efetivo**,`_linked`,`_validate_agenda_preserves_appointments`. **`get_availability` `verificada/estado/origem`,`_scheduled_slots`,`is_slot_available`,`_normalize_modality`,`hora`,`clinica`,`modalidade`.** 

## Consultas UI backend `get_calendar`
`STATUS_META`,`_normalize_modality`,`status`,`specialty`,`modality`,`is_demo`,`include_demo`,`isDemo`,`_emit`,`role`,`pacienteNome`,`triagem`,`_enriched`,`_is_demo`. `reagendado`,`concluido`,`cancelado`,`recusado`,`reagendadas...`,`block`. 

## Achados
`_schedule_entries` resolve a clínica efetiva; `_parse_id` aceita identificadores numéricos e strings.
Atualizações preservam o ID original do agendamento em vez de substituir o registro pela versão textual da rota.
A jornada de confirmação demonstrativa cria e recupera a notificação correspondente ao paciente.

## `_emit_appointment_notifications`
interno; **sem externo; `isDemo` skip; demo `is_demo`; `_emit`.** 

## Persistência
`agendamentos`,`slotKey/slotLocks` unique index,`appointment_calendar_*`,`_serialize`,`normalize_appointment`,`_apply`,**agendamento demo `isDemo`+`is_demo`+`dataOrigin`+`origem=demo`+`demonstrativo`; `slotAtivo`.** 
