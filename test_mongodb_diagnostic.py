"""Testes do diagnóstico somente leitura de MongoDB (sem conexão real)."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from pymongo.errors import OperationFailure, ServerSelectionTimeoutError

from scripts.verify_mongodb_integration import (
    EXIT_AUTH,
    EXIT_MISSING_URI,
    EXIT_UNREACHABLE,
    _classify_exception,
    main,
)


class MongoDiagnosticTests(unittest.TestCase):
    def test_missing_uri_reports_actionable_state_without_secret(self):
        output = io.StringIO()
        with patch(
            "scripts.verify_mongodb_integration.load_config",
            return_value={"MONGO_URI": "", "DB_NAME": "callmed"},
        ), redirect_stdout(output):
            code = main(["--json"])

        self.assertEqual(code, EXIT_MISSING_URI)
        report = json.loads(output.getvalue())
        self.assertEqual(report["status"], "erro")
        self.assertEqual(report["categoria"], "MONGO_URI ausente")
        self.assertNotIn("mongodb://", output.getvalue())
        self.assertNotIn("senha", output.getvalue().casefold())

    def test_auth_failure_is_classified(self):
        category, code = _classify_exception(
            OperationFailure("Authentication failed.", code=18)
        )
        self.assertEqual(code, EXIT_AUTH)
        self.assertIn("autentica", category.casefold())

    def test_dns_failure_is_classified_as_unreachable(self):
        category, code = _classify_exception(
            ServerSelectionTimeoutError("getaddrinfo failed")
        )
        self.assertEqual(code, EXIT_UNREACHABLE)
        self.assertIn("inalcan", category.casefold())

    def test_generic_server_selection_is_timeout(self):
        category, code = _classify_exception(
            ServerSelectionTimeoutError("No servers found yet")
        )
        self.assertEqual(code, EXIT_UNREACHABLE)
        self.assertIn("timeout", category.casefold())


if __name__ == "__main__":
    unittest.main()
