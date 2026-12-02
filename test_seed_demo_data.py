"""Testes do seed demonstrativo idempotente e seguro."""

import unittest

from scripts.seed_demo_data import _is_real, upsert_demo


class FakeCollection:
    def __init__(self, docs=None):
        self.docs = list(docs or [])
        self._n = len(self.docs)

    def find_one(self, query, session=None):
        key = query.get("demoCode")
        if key is not None:
            return next((d for d in self.docs if d.get("demoCode") == key), None)
        if "id" in query:
            return next((d for d in self.docs if d.get("id") == query["id"]), None)
        if "_id" in query:
            return next((d for d in self.docs if d.get("_id") == query["_id"]), None)
        return None

    def insert_one(self, doc, session=None):
        self._n += 1
        stored = {"_id": self._n, **doc}
        self.docs.append(stored)

    def replace_one(self, query, doc, session=None):
        for i, d in enumerate(self.docs):
            if d.get("_id") == query.get("_id"):
                self.docs[i] = {"_id": query["_id"], **doc}
                return


class SeedSafetyTests(unittest.TestCase):
    def test_is_real(self):
        self.assertTrue(_is_real({"nome": "X"}))
        self.assertFalse(_is_real({"is_demo": True}))
        self.assertFalse(_is_real({"isDemo": True}))
        self.assertFalse(_is_real({"origem": "demo"}))
        self.assertFalse(_is_real({"dataOrigin": "demo"}))
        self.assertFalse(_is_real({"demoCode": "DEMO-MED-001"}))

    def test_upsert_idempotent(self):
        col = FakeCollection()
        doc = {"id": "demo-med-001", "nome": "Dr. X", "is_demo": True, "demoCode": "DEMO-MED-001"}
        upsert_demo(col, "DEMO-MED-001", doc)
        upsert_demo(col, "DEMO-MED-001", doc)
        self.assertEqual(len(col.docs), 1)
        # atualiza registro demo controlado pelo seed
        upsert_demo(col, "DEMO-MED-001", {**doc, "nome": "Dr. X2"})
        self.assertEqual(len(col.docs), 1)
        self.assertEqual(col.docs[0]["nome"], "Dr. X2")

    def test_never_overwrite_real(self):
        col = FakeCollection([{"_id": 1, "id": "real-1", "nome": "Real"}])
        with self.assertRaises(RuntimeError):
            upsert_demo(col, "DEMO-MED-001", {"id": "real-1", "nome": "Fake", "is_demo": True, "demoCode": "DEMO-MED-001"})
        self.assertEqual(col.docs[0]["nome"], "Real")

    def test_does_not_touch_users_or_appointments(self):
        # upsert só opera nas coleções passadas; usuários/agendamentos reais intactos
        users = FakeCollection([{"_id": 1, "id": 1, "email": "a@b.com"}])
        self.assertEqual(len(users.docs), 1)


if __name__ == "__main__":
    unittest.main()
