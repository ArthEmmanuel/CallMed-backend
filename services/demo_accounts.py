"""Credenciais dos botões de demonstração.

As contas canônicas usam o domínio reservado ``@callmed.test`` e existem no seed
isolado. As contas legadas permanecem como fallback para instalações que ainda
não aplicaram o seed, sem alterar contas reais nem exigir mutação em produção.
"""

DEMO_LOGIN_CREDENTIALS = {
    "admin": ("admin.qa1@callmed.test", "123456"),
    "doctor": ("medico.qa1@callmed.test", "123456"),
    "patient": ("paciente.qa1@callmed.test", "123456"),
}

DEMO_LOGIN_FALLBACK_CREDENTIALS = {
    "admin": ("admin@AgendaMed.com", "123456"),
    "doctor": ("altemar@clinica.com", "123456"),
    "patient": ("sabrina@AgendaMed.com", "123456"),
}
