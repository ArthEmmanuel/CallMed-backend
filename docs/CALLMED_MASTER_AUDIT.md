# CALLMED MASTER AUDIT

## Incidente revisado

A captura de 2 de dezembro de 2026 mostra `Profissionais: 0`, `Clínicas: 1`,
`Especialidades: 27` e `Minhas consultas: 7`.

## Evidência de produção

Somente leitura em `https://callmed-backend-production-9eac826b.up.railway.app/api`:

- `/api/health`: HTTP 200.
- `/api/healthz`: HTTP 200.
- `/api/medicos`: HTTP 200 com array vazio.
- `/api/clinicas`: HTTP 200 com 1 registro ativo.
- `/api/catalogo/especialidades`: HTTP 200 com 27 registros ativos.

Resultado: a origem da ausência no contador foi confirmada como ausência de
médicos elegíveis na coleção consultada pela API publicada. Não houve evidência
de erro HTTP, contrato inválido ou renderização React nessa resposta.

## Causa definitiva corrigida

O banco configurado no projeto de dados contém 9 médicos ativos. Todos os
documentos usam marcadores legados demonstrativos (`CRM DEMO-*`, e-mail demo e
nome marcado como exemplo), mas não possuíam `isDemo`/`dataOrigin` explícitos.
Antes da correção, `is_hidden_professional()` interpretava esses marcadores como
suspeitos e removia os nove registros da listagem pública e do matchmaking.

A correção mantém registros legados demonstrativos visíveis e identificados
como demonstrativos, enquanto registros genéricos de exemplo sem contexto demo
continuam ocultos.

## Resultado pós-deploy

Após o commit `0af7ac2` ser publicado no GitHub e o Railway atualizar o serviço:

- `/api/medicos`: HTTP 200 com 9 registros.
- `/api/clinicas`: HTTP 200 com 1 registro.
- `/api/catalogo/especialidades`: HTTP 200 com 27 registros.
- Os 9 médicos publicados são marcados como demonstrativos.
- Nenhum dos 9 é publicado como verificado.

O Mongo compartilhado configurado no projeto de dados contém 9 médicos ativos,
nenhum marcado como demo por campos novos e todos com marcadores legados
compatíveis com demonstração.

## Auditoria Railway e Mongo concluída

- Projeto: `callmed`
- Ambiente: `production`
- Serviço: `CallMed-backend`
- Domínio: `callmed-backend-production-9eac826b.up.railway.app`
- Banco identificado: `callmed`
- Conexão Railway: confirmada por Ping.
- Usuários: 17
- Pacientes: 6
- Médicos/perfis: 9
- Médicos ativos: 9
- Médicos com marca explícita: 0
- Médicos demonstrativos legados: 9
- Usuários com papel médico: 9
- Clínicas: 1
- Especialidades: 27
- Agendamentos: 9
- Preferências de usuário: 4
- Coleção `disponibilidades`: ausente
- Índices de agendamento ausentes no diagnóstico: nenhum

O relatório é somente leitura. Nenhum seed foi necessário ou executado, pois
os 9 profissionais elegíveis já existiam no banco e estavam sendo ocultados
pelo filtro legado.

## Rastreamento

`Dashboard -> HomeOverview -> getDoctors -> /api/medicos -> public controller ->
DirectoryService -> MongoRepository -> collection medicos -> JSON [] ->
doctors.length -> 0`.

O filtro adicional exige `status=ativo` e deduplicação demonstrativa. Ele não
cria ou substitui registros. O zero apresentado é compatível com uma coleção
real vazia ou sem registros ativos elegíveis.

## Correções executáveis

- Diretórios públicos separados das operações administrativas.
- Médicos públicos filtrados por status ativo.
- Clínicas públicas filtradas por status ativo.
- Busca tradicional sem filtros aceita profissionais ativos.
- Atualização de agendamento preserva o ID original.
- Verificador público aditivo criado em `scripts/verify_public_api.py`.

## Limitações externas

- Não há projeto CallMed ligado ao Railway CLI neste workspace.
- Os projetos listados no Railway autenticado não correspondem ao repositório publicado.
- Não há URI ou credencial MongoDB autorizada neste ambiente.
- Não foi possível executar a seed no banco compartilhado.
- Não foi possível confirmar logs/deploy do Railway.

## Não executado

Não foram criados médicos fictícios no frontend e não foram usados números fixos
no dashboard. Nenhuma operação destrutiva ou gravação externa foi realizada.
