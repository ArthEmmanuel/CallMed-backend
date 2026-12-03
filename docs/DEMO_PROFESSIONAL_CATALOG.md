# Catálogo demonstrativo de profissionais

`scripts/seed_demo_professionals.py` mantém até 30 médicos demonstrativos
ativos, sem reduzir um catálogo que já ultrapasse essa meta. A seed reutiliza
as especialidades existentes, cria no máximo seis clínicas demonstrativas e
gera disponibilidades futuras. Não cria usuários, consultas ou notificações.

O modo padrão é somente leitura:

```powershell
python scripts/seed_demo_professionals.py --json
```

Para produção, execute somente depois de conferir o plano e o banco no serviço
Railway `CallMed-backend`/`production`. A habilitação é temporária no processo,
não altera variáveis persistentes do Railway:

```powershell
railway run --no-local --environment production --service CallMed-backend -- cmd.exe /c "set ENABLE_DEMO_DATA=true&& python scripts/seed_demo_professionals.py --apply"
```

A aplicação é idempotente. Perfis legados só recebem campos que estavam
ausentes; nomes demonstrativos duplicados são diferenciados e preservados em
`nomeOriginalDemo`, que não é retornado no diretório público. Usuários,
consultas e perfis não demonstrativos não são alterados.
