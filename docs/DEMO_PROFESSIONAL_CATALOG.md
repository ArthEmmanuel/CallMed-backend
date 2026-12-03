# Catálogo demonstrativo de profissionais

`scripts/seed_demo_professionals.py` mantém até 30 médicos demonstrativos
ativos, sem reduzir um catálogo que já ultrapasse essa meta. A seed lê todas
as especialidades ativas da coleção `especialidades`, distribui os perfis
demonstrativos para cobrir o catálogo e grava as associações usando os nomes e
IDs existentes. Perfis legados só são realocados entre especialidades quando
necessário para que os perfis da seed completem a cobertura. A seed cria no
máximo seis clínicas demonstrativas e gera disponibilidades futuras. Não cria
usuários, consultas ou notificações.

O modo padrão é somente leitura:

```powershell
python scripts/seed_demo_professionals.py --json
```

Confira a matriz real de cobertura, sem modificar o banco:

```powershell
python scripts/audit_demo_specialty_coverage.py
```

Para produção, execute somente depois de conferir o plano e o banco no serviço
Railway `CallMed-backend`/`production`. A habilitação é temporária no processo,
não altera variáveis persistentes do Railway:

```powershell
railway.cmd run --no-local --environment production --service CallMed-backend -- cmd.exe /c "set ENABLE_DEMO_DATA=true&& python scripts/seed_demo_professionals.py --apply"
```

A aplicação é idempotente. Perfis legados só são atualizados após validação da
origem demonstrativa; IDs, vínculos de usuário e dados de contato são
preservados. As especialidades são normalizadas para os IDs do catálogo ativo,
e flags de CRM/verificação são explicitamente mantidas como não verificadas.
Nomes demonstrativos duplicados são diferenciados e preservados em
`nomeOriginalDemo`, que não é retornado no diretório público. A segunda
execução não deve inserir médicos, clínicas ou disponibilidades adicionais.
Usuários, consultas e perfis não demonstrativos não são alterados.
