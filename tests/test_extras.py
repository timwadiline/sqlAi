"""Stockage, coffre, copie de table et écritures vérifiées. PostgreSQL et MariaDB si leurs ports sont donnés."""
import os
import sys
import types
import unittest
from unittest import mock

from support import app, database, rows, session

import extras


def fake_keyring():
    store = {}

    class Vault:
        pass

    return types.SimpleNamespace(
        store=store, get_keyring=lambda: Vault(),
        get_password=lambda s, a: store.get(a), set_password=lambda s, a, p: store.__setitem__(a, p),
        delete_password=lambda s, a: store.pop(a))


def register(s):
    app.SESSIONS[str(id(s))] = s
    return str(id(s))


class Data(unittest.TestCase):
    def test_save_and_load(self):
        extras.data_save({"key": "history", "value": [{"sql": "select 1", "conn": "a"}]})
        extras.data_save({"key": "theme", "value": "dark"})
        self.assertEqual(extras.data_load({})["history"][0]["sql"], "select 1")
        self.assertEqual(extras.data_load({})["theme"], "dark")
        with self.assertRaises(ValueError):
            extras.data_save({"key": "../x", "value": 1})


class Vault(unittest.TestCase):
    def test_password_only_goes_back_to_the_same_server(self):
        fake = fake_keyring()
        with mock.patch.dict(sys.modules, {"keyring": fake}):
            profile = {"name": "p", "kind": "postgresql", "host": "db", "vault": True}
            extras.vault_store({**profile, "password": "secret"})
            self.assertEqual(extras.vault_fill(profile)["password"], "secret")
            self.assertNotIn("password", extras.vault_fill({**profile, "host": "ailleurs"}))
            self.assertNotIn("password", extras.vault_fill({**profile, "vault": False}))
            app.store([profile])
            extras.vault_store({**profile, "vault": False})
            app.store([])
            self.assertEqual(fake.store, {})


class Copy(unittest.TestCase):
    def test_sqlite_to_sqlite(self):
        source, target = session(), app.Session({"kind": "sqlite", "database": str(database()), "name": "b"})
        data = {"schema": "main", "table": "clients", "target": register(target), "name": "copie", "create": True}
        self.assertEqual(extras.copy_table(source, data)["count"], 2)
        self.assertEqual(rows(target, "SELECT nom FROM copie ORDER BY id"), [["Alice"], ["SECRET-LIGNE"]])
        with self.assertRaisesRegex(ValueError, "existe déjà"):
            extras.copy_table(source, data)
        # tout ou rien : la première ligne en doublon annule l'ensemble
        target.run("DELETE FROM copie WHERE id = 1")
        with self.assertRaises(Exception):
            extras.copy_table(source, {**data, "create": False})
        self.assertEqual(rows(target, "SELECT id FROM copie"), [[2]])

    def test_refuses_readonly_target_and_same_table(self):
        source = session()
        readonly = session(readonly=True)
        with self.assertRaisesRegex(ValueError, "lecture seule"):
            extras.copy_table(source, {"schema": "main", "table": "clients", "target": register(readonly)})
        with self.assertRaisesRegex(ValueError, "même table"):
            extras.copy_table(source, {"schema": "main", "table": "clients", "target": register(source)})


class Demo(unittest.TestCase):
    def test_created_once_and_never_overwritten(self):
        paths = extras.demo({})
        s = app.Session({"kind": "sqlite", "database": paths["demo"], "name": "d"})
        s.run("DELETE FROM lignes")
        s.close()
        again = app.Session({"kind": "sqlite", "database": extras.demo({})["demo"], "name": "d"})
        self.assertEqual(rows(again, "SELECT count(*) FROM lignes"), [[0]])
        again.close()


class SafeWrites(unittest.TestCase):
    def test_commit_and_rollback(self):
        s = session()
        for commit, expected in ((False, 2), (True, 0)):
            r = extras.safe_begin(s, {"statements": ["DELETE FROM commandes WHERE client_id = 2", "-- x\nDELETE FROM clients WHERE id = 2"]})
            self.assertEqual(r["counts"], [1, 1])
            other = app.Session({**s.cfg})  # vu d'ailleurs, rien n'est validé pour l'instant
            self.assertEqual(len(rows(other, "SELECT * FROM clients")), 2)
            other.close()
            extras.safe_end(s, {"ticket": r["ticket"], "commit": commit})
            self.assertEqual(len(rows(s, "SELECT * FROM clients WHERE id = 2")), 0 if commit else 1)
        with self.assertRaisesRegex(ValueError, "annulées"):
            extras.safe_end(s, {"ticket": r["ticket"], "commit": True})

    def test_refusals(self):
        s = session()
        for statements in (["DROP TABLE clients"], ["DELETE FROM clients; COMMIT"], ["DELETE FROM clients", "COMMIT"]):
            with self.assertRaises(Exception):
                extras.safe_begin(s, {"statements": statements})
        self.assertEqual(len(rows(s, "SELECT * FROM clients")), 2)
        with self.assertRaises(ValueError):
            extras.safe_begin(session(readonly=True), {"statements": ["DELETE FROM clients"]})
        s.run("BEGIN")
        self.assertIn("skipped", extras.safe_begin(s, {"statements": ["DELETE FROM clients"]}))

    def test_uses_the_session_and_blocks_it(self):
        s = session()
        s.run("CREATE TEMP TABLE clients(id INTEGER)")  # masque la vraie table, comme pour une requête normale
        s.run("INSERT INTO clients VALUES(1)")
        r = extras.safe_begin(s, {"statements": ["DELETE FROM clients"]})
        self.assertEqual(r["counts"], [1])
        with self.assertRaisesRegex(ValueError, "en cours"):
            s.run("SELECT 1")
        extras.abandon(s)
        self.assertEqual(rows(s, "SELECT * FROM clients"), [[1]])
        self.assertEqual(len(rows(s, "SELECT * FROM main.clients")), 2)

    def test_timeout_rolls_back(self):
        s = session()
        with mock.patch.object(extras, "HOLD", 0.2):
            r = extras.safe_begin(s, {"statements": ["DELETE FROM commandes"]})
        extras.PENDING[r["ticket"]][1].join(2) if r["ticket"] in extras.PENDING else None
        self.assertEqual(len(rows(s, "SELECT * FROM commandes")), 3)


PG, MY = os.environ.get("SQLAI_PG_PORT"), os.environ.get("SQLAI_MY_PORT")


@unittest.skipUnless(PG and MY, "SQLAI_PG_PORT et SQLAI_MY_PORT non définis")
class Servers(unittest.TestCase):
    def pg(self):
        return app.Session({"kind": "postgresql", "host": "127.0.0.1", "port": PG, "user": "postgres",
                            "password": os.environ.get("SQLAI_PG_PASSWORD", ""), "database": "postgres", "name": "pg"})

    def my(self):
        return app.Session({"kind": "mysql", "host": "127.0.0.1", "port": MY, "user": os.environ.get("SQLAI_MY_USER", "u"),
                            "password": os.environ.get("SQLAI_MY_PASSWORD", "p"), "database": "test_a", "name": "my"})

    def test_copy_between_engines(self):
        pg, my, lite = self.pg(), self.my(), session()
        pg.run("DROP TABLE IF EXISTS src, back; CREATE TABLE src(id serial PRIMARY KEY, nom text, prix numeric(8,2), "
               "ok boolean, cree timestamptz, doc jsonb, bin bytea, tags text[], u uuid, jour date);"
               "INSERT INTO src(nom,prix,ok,cree,doc,bin,tags,u,jour) VALUES "
               "('é%s', 12.50, true, '2026-01-02 03:04:05+00', '{\"a\":1}', '\\x0102', '{x,y}', gen_random_uuid(), '2026-02-03'),"
               "(NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL)")
        my.run("DROP TABLE IF EXISTS src")
        for target, name in ((my, "src"), (lite, "src"), (pg, "back")):
            data = {"schema": "public", "table": "src", "target": register(target), "name": name, "create": True}
            self.assertEqual(extras.copy_table(pg, data)["count"], 2, target.kind)
            self.assertEqual(rows(target, f"SELECT nom FROM {name} ORDER BY id"), [["é%s"], [None]], target.kind)
        # retour depuis MariaDB vers PostgreSQL et SQLite
        for target in (pg, lite):
            data = {"schema": "test_a", "table": "src", "target": register(target), "name": "from_my", "create": True}
            if target is pg:
                pg.run("DROP TABLE IF EXISTS from_my")
            self.assertEqual(extras.copy_table(my, data)["count"], 2, target.kind)

    def test_next_insert_after_copy(self):
        pg = self.pg()
        pg.run("DROP TABLE IF EXISTS clients, ident; CREATE TABLE clients(id serial PRIMARY KEY, nom text, ville text); "
               "CREATE TABLE ident(id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY, nom text, ville text)")
        try:
            for name in ("clients", "ident"):  # compteur classique, puis colonne « identité »
                result = extras.copy_table(session(), {"schema": "main", "table": "clients",
                                                       "target": register(pg), "name": name})
                self.assertEqual(result, {"count": 2, "warning": ""})
                pg.run(f"INSERT INTO {name}(nom) VALUES('nouveau')")
                self.assertEqual(rows(pg, f"SELECT max(id) FROM {name}"), [[3]])
        finally:
            pg.run("DROP TABLE clients, ident")

    def test_safe_writes(self):
        for s in (self.pg(), self.my()):
            if s.kind == "mysql":
                s.run("CREATE DATABASE IF NOT EXISTS test_b")  # absente d'un serveur neuf
            s.run("DROP TABLE IF EXISTS w")
            s.run("CREATE TABLE w(id int PRIMARY KEY)" + (" ENGINE=InnoDB" if s.kind == "mysql" else ""))
            s.run("INSERT INTO w VALUES (1),(2),(3)")
            r = extras.safe_begin(s, {"statements": ["DELETE FROM w WHERE id > 1"]})
            self.assertEqual(r["counts"], [2])
            extras.safe_end(s, {"ticket": r["ticket"], "commit": False})
            self.assertEqual(len(rows(s, "SELECT * FROM w")), 3, s.kind)
            sneaky = {"statements": ["DELETE FROM w; COMMIT"]}
            if s.kind == "mysql":  # renoncé avant d'exécuter
                self.assertIn("skipped", extras.safe_begin(s, sneaky))
            else:
                with self.assertRaises(Exception):
                    extras.safe_begin(s, sneaky)
            self.assertEqual(len(rows(s, "SELECT * FROM w")), 3, s.kind)
            s.run("SET search_path = pg_temp, public" if s.kind == "postgresql" else "USE test_b")
            s.run("SET search_path = public" if s.kind == "postgresql" else "USE test_a")
            r = extras.safe_begin(s, {"statements": ["UPDATE w SET id = id + 10"]})
            extras.safe_end(s, {"ticket": r["ticket"], "commit": True})
            self.assertEqual(rows(s, "SELECT min(id) FROM w"), [[11]], s.kind)


if __name__ == "__main__":
    unittest.main()
