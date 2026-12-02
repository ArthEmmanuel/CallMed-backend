import unittest
from unittest.mock import patch

from scripts.verify_public_api import count_array, verify


class PublicApiVerifierTests(unittest.TestCase):
    def test_count_array_only_accepts_lists(self):
        self.assertEqual(count_array([]), 0)
        self.assertEqual(count_array([{"id": 1}]), 1)
        self.assertIsNone(count_array({"items": []}))

    @patch("scripts.verify_public_api.fetch_json")
    def test_verify_collects_public_counts(self, fetch_json):
        fetch_json.side_effect = [
            (200, {"status": "ok"}),
            (200, []),
            (200, [{"id": 1, "nome": "Clínica"}]),
            (200, [{"id": 1, "nome": "Cardiologia"}]),
        ]

        result = verify("https://example.test/api", 1)

        self.assertEqual(result["medicos"]["count"], 0)
        self.assertEqual(result["clinicas"]["count"], 1)
        self.assertEqual(result["especialidades"]["count"], 1)
        self.assertTrue(all(item["status"] == 200 for item in result.values()))


if __name__ == "__main__":
    unittest.main()
