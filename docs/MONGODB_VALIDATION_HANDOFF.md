# Validação MongoDB e cobertura de especialidades

Este documento registra a validação feita no banco MongoDB realmente usado
pelo backend em produção e o resultado da seed de cobertura por modalidade.
Nenhuma URI, senha, token ou dado pessoal é reproduzido aqui.

## Resultado

- Banco validado: `callmed` (ambiente de produção do Railway).
- Catálogo ativo: **27 especialidades**.
- Meta dinâmica: `2 × especialidades ativas` = **54 profissionais**.
- Antes da seed: 30 profissionais demonstrativos, 2 especialidades com par
  exclusivo completo e 42 vagas exclusivas faltantes.
- Seed aplicada: **42 novos profissionais** (25 exclusivamente presenciais e
  17 exclusivamente online) e **84 disponibilidades futuras**.
- Nenhuma clínica, usuário, paciente, consulta ou profissional existente foi
  criado, removido ou sobrescrito.
- Depois da seed: 72 profissionais demonstrativos elegíveis, 27/27
  especialidades com par exclusivo, 0 vagas faltantes e cobertura completa.

## Idempotência

A seed foi executada duas vezes no banco de produção:

| Execução | Médicos inseridos | Disponibilidades inseridas | Clínicas inseridas | Atualizações |
|---|---:|---:|---:|---:|
| 1 | 42 | 84 | 0 | 0 |
| 2 | 0 | 0 | 0 | 0 |

A segunda execução também confirmou:

- 72 médicos totais, todos ativos e demonstrativos;
- 174 disponibilidades totais;
- 0 IDs de médico duplicados;
- 0 nomes demonstrativos duplicados;
- 0 vínculos de usuário criados para os médicos demonstrativos;
- 0 atualizações de perfis legados ou do catálogo;
- 0 inserções adicionais no plano seguinte.

## Auditoria de cobertura

O comando somente leitura:

```powershell
python scripts/audit_demo_specialty_coverage.py --json
```

foi executado contra o banco de produção e retornou código 0 com:

```text
especialidades_ativas=27
especialidades_com_par_exclusivo=27
profissionais_demo_elegiveis=72
minimo_profissionais_necessario=54
slots_exclusivos_faltantes=0
cobertura_completa=true
```

A auditoria falha quando falta o perfil presencial, falta o perfil online, os
dois perfis usam o mesmo registro, a modalidade está errada, o vínculo com a
especialidade está errado ou o perfil não é elegível no matchmaking real.

## Validação do matchmaking

Além da auditoria, o serviço de matchmaking foi executado em modo somente
leitura contra os dados persistidos. Foram validados:

- as 27 especialidades ativas;
- 54 perfis exclusivos (42 novos e 12 já existentes);
- filtro por modalidade `PRESENCIAL` e `ONLINE`;
- busca sem filtro de modalidade;
- preferência de gênero com filtro obrigatório;
- cidade e clínica;
- disponibilidade por data e por data + horário específico.

Resultado: **373 verificações, 0 falhas**. Nenhum perfil exclusivamente
online apareceu em busca presencial e vice-versa.

A validação também confirmou que consultar um horário exato não interrompe a
busca quando outro profissional da mesma especialidade não possui aquele
horário; o profissional sem o horário é apenas descartado.

## Segurança e preservação

- A seed é estritamente aditiva e usa IDs determinísticos.
- Conflitos com registros existentes cancelam o plano em vez de sobrescrever.
- Os novos perfis são marcados como demonstrativos, com CRM não verificado,
  `verificado=false` e vínculo de especialidade por ID.
- Perfis presenciais têm uma única clínica e uma única agenda.
- Perfis online não têm clínica física.
- Nenhum usuário, paciente, agendamento ou dado real foi alterado.
- A URI do MongoDB e as credenciais não foram impressas nem commitadas.

## Comandos de reprodução

```powershell
# Plano sem escrita
python scripts/seed_demo_professionals.py --json

# Auditoria somente leitura
python scripts/audit_demo_specialty_coverage.py --json

# Aplicação (requer acesso ao ambiente e autorização)
$env:ENABLE_DEMO_DATA = "true"
python scripts/seed_demo_professionals.py --apply --json

# Testes
python -m unittest test_backend test_demo_fixtures test_demo_journeys `
  test_modality_and_demo test_mongodb_diagnostic test_public_api_verifier `
  test_seed_demo_data test_seed_demo_professionals -q
```

## Observação sobre login

O login demonstrativo usado no ambiente local não está disponível no banco de
produção. Por isso a validação do matchmaking foi feita chamando o serviço com
os dados reais do banco, em modo somente leitura, em vez de usar uma conta
demonstrativa de paciente em produção.
