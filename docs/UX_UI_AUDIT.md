# UX_UI_AUDIT

## Dashboard `HomeOverview` (causa + correção)
**Causa dos zeros `0` Profissionais/Clínicas:** `directoryLoading`/`directoryErrors`... `doctors.length`/`clinics.length`. **Não hardcode.** 
**Agora**: `value=directoryLoading?"…":directoryErrors.X?"—":len`. **não 0 em loading/erro.** `directoryLoading`; `directoryErrors`. 
**Texto introdutório cortado**: `.welcome display:flex`. 
**Correção**: `.welcome{flex-wrap:wrap}`,`.welcome>div{min-width:0;flex:1 1 280px}`,`.welcome p{overflow-wrap:anywhere;word-break:break-word;max-width:100%}`,`.welcome h1`,`.welcome-icon flex 0 0`. 
**Cards**: `.overview-grid repeat(4,minmax(0,1fr))`,`.overview-card min-width:0;width:100%;flex-wrap:wrap`,`.overview-card-copy min-width:0`,`overflow-wrap`,`.overview-arrow flex-shrink:0`,`margin-left:auto`. `@media 980→2`,`@media 480→1`. 
**`overview-arrow`...** 
**`overflow-x:hidden`,`.app-shell width:min(1200px,calc(100%-48px))`,`@media480 calc(100%-24px)`,`.panel`,`.app-shell/.care-shell/.panel max-width:100%;min-width:0`,`box-sizing:border-box`,`body min-width:320px`. 
**`@media 980/760/480`; `home-feature-grid`; dark.** 
**greeting** `user?.nome...split(/\s+/)[0]||"bem-vindo(a)"`. 
**`appointmentsLoading`/`appointmentsError`.** 
**não números fixos; `_scenario`; real counts; não contar paciente como médico; `_dedup`; `isDemo` contabiliza mas marca fictício; `directoryErrors`; `_next...`.** 

## Seletores Consultas (`AgendaCalendar`)
`Modalidade Todas/PRESENCIAL/Presencial/ONLINE/Online`, `PRESENCIAL`/`ONLINE`. 
`Status Todos/pendente_confirmacao/confirmado/reagendado/concluido/recusado/cancelado`. `STATUS_META` `Solicitação pendente/Confirmada/Reagendada/Concluída/Recusada/Cancelada`. 
**selectors**: `option value`+label; `_state`; `useEffect`; `getCalendar`; `setModality`/`setStatus`; CSS `select,option{color:var(--ink);background}` + `max-width`. **não texto invisível.** 
Filtros combinados; `_normalize_modality`; `_normalize`. `Todos/Todas`. 
**Indicadores**: `reagendado→Reagendadas`,`concluido→Concluídas`,`cancelado→Canceladas`,`bloqueios`; real; `get_calendar`. 

## Consistência + responsividade
`overview`,`overview-card`,`directory-card`,`doctor-card`,`match-badge`,`Feedback`,`Button`,`styles`,`PRESENCIAL`/`ONLINE`,`Perfil demonstrativo`,`isDemo`. 
`@media 320/375/430/480/600/760/840/980`, `flex-wrap`,`grid`,`min-width:0`. dark + `prefers-reduced-motion`. 
**acessibilidade**: `aria-*`,`label`,`focus`,`Button`,`role`,`aria-live`,`STATUS`. `no console errors`. 

## estados
`directoryLoading`,`appointmentsLoading`,`appointmentsError`,`directoryErrors`,`matchBusy`,`matchError`,`matchMessage`,`match-empty-state`,`Feedback`,`onRetry`,`directoryReloadKey`,`appointmentsReloadKey`,`empty-state`. 

## Pendência honesta
Validado com `npm test` (18 testes), `npm run build` e `npm run test:e2e` em navegador headless.
Responsividade foi percorrida nas larguras configuradas pelo Playwright; não houve persistência de screenshots nesta revisão.
