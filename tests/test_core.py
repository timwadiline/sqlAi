import base64
import io
import unittest
import zipfile

from support import app, rows, session

import advanced
import engines
import features
import mcp_server

REF = {"schema": "main", "table": "clients"}


class Core(unittest.TestCase):
    def test_query_and_limit(self):
        result = session().run("select * from commandes order by id", 2)["results"][0]
        self.assertEqual(len(result["rows"]), 2)
        self.assertTrue(result["truncated"])

    def test_readonly(self):
        with self.assertRaises(Exception):
            session(readonly=True).run("delete from clients")

    def test_rows_insert_update_delete(self):
        s = session()
        features.insert_row(s, {**REF, "values": {"id": 3, "nom": "Zoé"}})
        s.update({**REF, "column": "ville", "key": {"id": 3}, "value": "Nice"})
        self.assertEqual(rows(s, "select ville from clients where id=3"), [["Nice"]])
        with self.assertRaises(ValueError):
            features.delete_rows(s, {**REF, "keys": [{"id": 3}, {"id": 99}]})
        self.assertEqual(rows(s, "select count(*) from clients"), [[3]])
        features.delete_rows(s, {**REF, "keys": [{"id": 3}]})
        self.assertEqual(rows(s, "select count(*) from clients"), [[2]])

    def test_import_is_all_or_nothing(self):
        s = session()
        with self.assertRaises(ValueError):
            features.import_file(s, {**REF, "format": "csv", "text": "id,nom\n5,a\n1,doublon\n"})
        self.assertEqual(rows(s, "select count(*) from clients"), [[2]])

    def test_excel(self):
        data = features.xlsx({"columns": ["a"], "rows": [["<x>"]]})["data"]
        self.assertIsNone(zipfile.ZipFile(io.BytesIO(base64.b64decode(data))).testzip())

    def test_plan_never_runs_second_statement(self):
        s = session()
        with self.assertRaises(Exception):
            advanced.plan(s, {"sql": "select 1; delete from clients"})
        self.assertEqual(rows(s, "select count(*) from clients"), [[2]])

    def test_relations(self):
        links = advanced.relations(session(), {})
        self.assertEqual([(l["column"], l["ref_table"]) for l in links], [("client_id", "clients")])

    def test_backup_restore(self):
        s = session()
        saved = advanced.backup(s, {})["path"]
        s.run("delete from commandes")
        with open(saved, "rb") as handle:
            advanced.restore(s, {"content": base64.b64encode(handle.read()).decode()})
        self.assertEqual(rows(s, "select count(*) from commandes"), [[3]])

    def test_diagnostic(self):
        titles = [f["title"] for f in engines.diagnose(session(), {})["findings"]]
        self.assertIn("Clé étrangère sans index : commandes.client_id", titles)

    def test_passwords_are_not_saved(self):
        app.api("connect", {"kind": "sqlite", "database": str(session().cfg["database"]),
                            "name": "p", "password": "hunter2", "save": True})
        self.assertNotIn("hunter2", app.CONFIG.read_text("utf-8"))

    def test_edit_keeps_password_only_for_same_server(self):
        base = {"kind": "sqlite", "database": str(session().cfg["database"]), "name": "e", "host": "a"}
        first = app.api("connect", {**base, "password": "secret"})["id"]
        same = app.api("connect", {**base, "reuse": first})["id"]
        other = app.api("connect", {**base, "host": "ailleurs", "reuse": first})["id"]
        self.assertEqual(app.SESSIONS[same].request.get("password"), "secret")
        self.assertFalse(app.SESSIONS[other].request.get("password"))

    def test_mcp_refuses_writes(self):
        s = session(readonly=True)
        self.assertEqual(mcp_server.read_query(s, "select 1")["rows"], [[1]])
        for sql in ("delete from clients", "select 1; delete from clients", "attach 'x.db' as x"):
            with self.assertRaises(Exception):
                mcp_server.read_query(s, sql)


if __name__ == "__main__":
    unittest.main()
