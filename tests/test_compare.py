"""Comparaison de structures : le script appliqué à B doit faire disparaître les différences.
SQLite toujours ; PostgreSQL et MariaDB si SQLAI_PG_PORT et SQLAI_MY_PORT sont définis. Navigateur requis."""
import os
import unittest

from support import app, database

from test_browser import serve, sync_playwright

PG, MY = os.environ.get("SQLAI_PG_PORT"), os.environ.get("SQLAI_MY_PORT")

COMPARE = """async ([a, b]) => {
  const [[A, SA], [B, SB]] = await Promise.all([a, b].map(readStructure));
  return diffSchemas(A, B, window.kindUnderTest, window.kindUnderTest, SA, SB);
}"""

# La référence A, puis la base B en retard. {auto} : type de clé propre au moteur.
REFERENCE = [
    "CREATE TABLE clients(id int PRIMARY KEY, nom varchar(80), ville varchar(80), email varchar(120))",
    "CREATE TABLE commandes(id int PRIMARY KEY, client_id int, jour date)",
    "CREATE TABLE avis(id int PRIMARY KEY, client_id int, note int, CONSTRAINT fk_avis FOREIGN KEY (client_id) REFERENCES clients(id))",
    "CREATE INDEX ix_ville ON clients(ville, nom)",
    "CREATE UNIQUE INDEX ux_email ON clients(email)",
    "CREATE INDEX ix_jour ON commandes(jour)",
    "CREATE INDEX ix_note ON avis(note)",
]
LATE = [
    "CREATE TABLE clients(id int PRIMARY KEY, nom varchar(80), ville varchar(80))",
    "CREATE TABLE commandes(id int PRIMARY KEY, client_id int, jour date)",
    "CREATE INDEX ix_ville ON clients(ville)",       # même nom, autre définition
    "CREATE INDEX autre_nom ON commandes(jour)",     # même définition, autre nom : pas une différence
    "CREATE INDEX ix_trop ON commandes(jour, client_id)",  # en trop
]
# Lien ajouté sur une table existante (impossible à rejouer dans SQLite).
LINK = "ALTER TABLE commandes ADD CONSTRAINT fk_client FOREIGN KEY (client_id) REFERENCES clients(id) ON DELETE CASCADE"


@unittest.skipUnless(sync_playwright, "playwright absent")
class Compare(unittest.TestCase):
    def check(self, kind, a, b, extra=()):
        first, second = app.Session(a), app.Session(b)
        for s, statements in ((first, [*REFERENCE, *extra]), (second, LATE)):
            for statement in statements:
                s.run(statement)
        app.SESSIONS.update(a=first, b=second)
        server = serve(app.Handler)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/#{app.TOKEN}")
                page.wait_for_selector("#dlg[open]")
                page.evaluate(f"window.kindUnderTest = '{kind}'")
                found = page.evaluate(COMPARE, ["a", "b"])
                labels = sorted({(line[0], line[1].split(" · ")[-1]) for line in found["lines"]})
                kinds = [line[0] for line in found["lines"]]
                self.assertEqual(kinds.count("Colonne absente de B"), 1, labels)
                self.assertEqual(kinds.count("Table absente de B"), 1, labels)
                self.assertIn(("Index différent", "ix_ville"), labels)
                self.assertIn(("Index absent de B", "ux_email"), labels)
                self.assertIn(("Index en trop dans B", "ix_trop"), labels)
                self.assertNotIn("autre_nom", [name for _, name in labels])
                if extra:
                    self.assertIn(("Clé étrangère absente de B", "fk_client"), labels)
                # On applique le script, en activant aussi les lignes prudemment commentées des index.
                script = "\n".join(l[3:] if l.startswith("-- DROP INDEX") or l.startswith("-- CREATE") else l
                                   for l in found["script"].splitlines())
                second.run(script)
                left = page.evaluate(COMPARE, ["a", "b"])["lines"]
                self.assertEqual(left, [], script)
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            app.SESSIONS.clear()
            first.close()
            second.close()

    def test_sqlite(self):
        self.check("sqlite", *[{"kind": "sqlite", "database": str(database()) + suffix, "create": True}
                               for suffix in ("a", "b")])

    @unittest.skipUnless(PG, "SQLAI_PG_PORT non défini")
    def test_postgresql(self):
        base = {"kind": "postgresql", "host": "127.0.0.1", "port": PG, "user": "postgres",
                "password": os.environ.get("SQLAI_PG_PASSWORD", "")}
        admin = app.Session({**base, "database": "postgres"})
        for name in ("cmp_a", "cmp_b"):
            admin.run(f"DROP DATABASE IF EXISTS {name}")
            admin.run(f"CREATE DATABASE {name}")
        admin.close()
        self.check("postgresql", {**base, "database": "cmp_a"}, {**base, "database": "cmp_b"}, [LINK])

    @unittest.skipUnless(MY, "SQLAI_MY_PORT non défini")
    def test_mariadb(self):
        base = {"kind": "mysql", "host": "127.0.0.1", "port": MY, "user": os.environ.get("SQLAI_MY_USER", "u"),
                "password": os.environ.get("SQLAI_MY_PASSWORD", "p")}
        admin = app.Session({**base, "database": "test_a"})
        for name in ("cmp_a", "cmp_b"):
            admin.run(f"DROP DATABASE IF EXISTS {name}")
            admin.run(f"CREATE DATABASE {name}")
        admin.close()
        self.check("mysql", {**base, "database": "cmp_a"}, {**base, "database": "cmp_b"}, [LINK])


if __name__ == "__main__":
    unittest.main()
