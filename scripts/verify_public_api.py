"""Verificacao somente leitura da API publica do CallMed.

Consulta healthcheck, profissionais, clinicas e especialidades sem imprimir
dados pessoais ou credenciais. Nao cria registros e nao grava no MongoDB.
"""

from __future__ import annotations

import argparse
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_API_URL = (
    "https://callmed-backend-production-9eac826b.up.railway.app/api"
)


def fetch_json(base_url: str, path: str, timeout: float) -> tuple[int, object]:
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    request = Request(url, headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        return error.code, None
    except (URLError, TimeoutError, json.JSONDecodeError):
        return 0, None


def count_array(payload: object) -> int | None:
    if not isinstance(payload, list):
        return None
    return len(payload)


def verify(base_url: str, timeout: float) -> dict:
    checks = {}
    for name, path in (
        ("health", "health"),
        ("medicos", "medicos"),
        ("clinicas", "clinicas"),
        ("especialidades", "catalogo/especialidades"),
    ):
        status, payload = fetch_json(base_url, path, timeout)
        checks[name] = {
            "status": status,
            "array": isinstance(payload, list),
            "count": count_array(payload),
        }
    return checks


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Verifica contagens publicas da API sem acessar MongoDB."
    )
    parser.add_argument("--base-url", default=DEFAULT_API_URL)
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args(argv)

    checks = verify(args.base_url, args.timeout)
    if args.json_output:
        print(json.dumps(checks, ensure_ascii=False))
    else:
        for name, result in checks.items():
            count = result["count"]
            count_label = str(count) if count is not None else "formato-invalido"
            print(
                f"{name}: HTTP {result['status']} "
                f"| array={str(result['array']).lower()} | count={count_label}"
            )

    if any(result["status"] != 200 for result in checks.values()):
        return 1
    if any(not result["array"] for name, result in checks.items() if name != "health"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
