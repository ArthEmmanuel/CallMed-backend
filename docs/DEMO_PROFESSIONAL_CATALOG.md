# Catálogo demonstrativo de profissionais

`scripts/seed_demo_professionals.py` garante, para cada especialidade ativa,
um profissional demonstrativo exclusivamente presencial e outro
exclusivamente online. A quantidade mínima é calculada em tempo de execução:
`2 × especialidades ativas`. Profissionais e clínicas existentes são
preservados; a seed adiciona somente os perfis e disponibilidades necessários.
Os vínculos usam os IDs existentes no catálogo ativo. A seed mantém até seis
clínicas demonstrativas quando são necessárias para os atendimentos
presenciais. Não cria usuários, consultas ou notificações.

Um perfil só conta para a cobertura quando o matchmaking reconhece sua
especialidade e modalidade, há disponibilidade futura persistida e o serviço
de agendamento confirma um horário disponível. Os dois perfis de cada
especialidade são distintos e não compartilham modalidade.

O modo padrão é somente leitura:

```powershell
python scripts/seed_demo_professionals.py --json
```

Confira a matriz real de cobertura, incluindo modalidades exclusivas e
disponibilidades verificadas pelo serviço de agendamento, sem modificar o
banco:

```powershell
python scripts/audit_demo_specialty_coverage.py
```

Para produção, execute somente depois de conferir o plano e o banco no serviço
Railway `CallMed-backend`/`production`. A habilitação é temporária no processo,
não altera variáveis persistentes do Railway:

```powershell
railway.cmd run --no-local --environment production --service CallMed-backend -- cmd.exe /c "set ENABLE_DEMO_DATA=true&& python scripts/seed_demo_professionals.py --apply"
```

A aplicação é estritamente aditiva e idempotente. IDs e códigos são
determinísticos por especialidade e modalidade; conflitos com qualquer registro
existente cancelam o plano, sem substituir documentos. Os novos perfis são
marcados como demonstrativos, possuem dados fictícios, CRM não verificado,
especialidade vinculada por ID, modalidade exclusiva e agenda/disponibilidade
futura. A segunda execução não deve inserir registros adicionais. Usuários,
consultas e perfis existentes não são alterados.
