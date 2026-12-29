"""Comparaison : le script appliqué à B doit faire disparaître les différences (structure, puis données).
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

# La référence A, puis la base B en retard.
REFERENCE = [
    "CREATE TABLE clients(id int PRIMARY KEY, nom varchar(80) NOT NULL, ville varchar(80) DEFAULT 'Lyon', "
    "email varchar(120), actif int NOT NULL DEFAULT 1)",
    "CREATE TABLE commandes(id int PRIMARY KEY, client_id int, jour date)",
    "CREATE TABLE avis(id int PRIMARY KEY, client_id int, note int NOT NULL DEFAULT 3, "
    "CONSTRAINT ck_note CHECK (note BETWEEN 0 AND 5), "
    "CONSTRAINT fk_avis FOREIGN KEY (client_id) REFERENCES clients(id))",
    "CREATE INDEX ix_ville ON clients(ville, nom)",
    "CREATE UNIQUE INDEX ux_email ON clients(email)",
    "CREATE INDEX ix_jour ON commandes(jour)",
    "CREATE INDEX ix_note ON avis(note)",
    "CREATE VIEW v_clients AS SELECT id, nom FROM clients WHERE actif = 1",
    "CREATE VIEW a_noms AS SELECT nom FROM v_clients",  # à créer après v_clients
    "CREATE VIEW v_jours AS SELECT jour FROM commandes",
]
LATE = [
    "CREATE TABLE clients(id int PRIMARY KEY, nom varchar(80), ville varchar(80))",
    "CREATE TABLE commandes(id int PRIMARY KEY, client_id int, jour date)",
    "CREATE INDEX ix_ville ON clients(ville)",       # même nom, autre définition
    "CREATE INDEX autre_nom ON commandes(jour)",     # même définition, autre nom : pas une différence
    "CREATE INDEX ix_trop ON commandes(jour, client_id)",  # en trop
    "CREATE VIEW v_jours AS SELECT jour, id FROM commandes",  # autre définition
    "CREATE VIEW v_trop AS SELECT id FROM commandes",
]
# Ajoutés sur une table existante (impossible à rejouer dans SQLite).
ALTERS = [
    "ALTER TABLE commandes ADD CONSTRAINT fk_client FOREIGN KEY (client_id) REFERENCES clients(id) ON DELETE CASCADE",
    "ALTER TABLE commandes ADD CONSTRAINT ck_jour CHECK (jour > '2000-01-01')",
]


def activate(script):
    """Ce que fait l'utilisateur après relecture : retirer « -- » devant les instructions proposées."""
    lines, inside = [], False
    for line in script.split("\n"):
        inside = inside or line.startswith(("-- DROP ", "-- CREATE ", "-- ALTER ", "-- DELETE "))
        lines.append(line[3:] if inside and line.startswith("-- ") else line)
        inside = inside and not line.rstrip().endswith(";")
    return "\n".join(lines)


# Données : {blob} et {moment} dépendent du moteur.
DATA_TABLES = [
    "CREATE TABLE parents(id {serial}, nom varchar(200), prix numeric(8,2), actif boolean, jour date, "
    "moment {moment}, brut {blob})",
    "CREATE TABLE enfants(a int, b int, parent_id int, note text, PRIMARY KEY (a, b), "
    "FOREIGN KEY (parent_id) REFERENCES parents(id))",
    "CREATE TABLE journal(message varchar(100), niveau int)",
]
DATA_A = [
    "INSERT INTO parents(id, nom, prix, actif, jour, moment, brut) VALUES "
    "(1,'Alice',10.50,TRUE,'2026-01-02','2026-01-02 08:30:00',{bytes}),"
    "(2,'L''été ; -- \\\\ 100% :x\nligne 2',-3.00,FALSE,NULL,NULL,NULL),"
    "(3,'Zoé',0.00,TRUE,'2026-03-04','2026-03-04 23:59:59',NULL)",
    "INSERT INTO enfants VALUES (1,1,1,'un'),(1,2,3,'deux'),(2,1,2,NULL)",
    "INSERT INTO journal VALUES ('ok',1),('ok',1),('nouveau',2)",
]
DATA_B = [
    "INSERT INTO parents(id, nom, prix, actif, jour, moment, brut) VALUES "
    "(1,'Alicia',10.50,FALSE,'2026-01-02','2026-01-02 08:30:00',NULL),"
    "(9,'en trop\nsur deux lignes; DROP TABLE parents',1.00,TRUE,NULL,NULL,NULL),"
    "(3,'Zoé',0.00,TRUE,'2026-03-04','2026-03-04 23:59:59',NULL)",
    "INSERT INTO enfants VALUES (1,1,1,'ancien'),(7,7,9,'en trop')",
    "INSERT INTO journal VALUES ('ok',1),('vieux',0)",
]
TABLES = ["parents", "enfants", "journal"]

SYNC = """async ([a, b, names]) => {
  const results = new Map();
  for (const name of names) results.set(name, await api('data_table', {id:a, target:b, table:name}));
  const links = (await api('structure', {id:b})).foreign_keys;
  const A = {name:'A', kind:window.kindUnderTest}, B = {name:'B', kind:window.kindUnderTest};
  const entries = names.map(name => ({name, label:name}));
  return {results:Object.fromEntries(results), script:dataScript(results, parentsFirst(entries, links), A, B)};
}"""


@unittest.skipUnless(sync_playwright, "playwright absent")
class Compare(unittest.TestCase):
    def on_page(self, kind, a, b, work):
        first, second = app.Session(a), app.Session(b)
        app.SESSIONS.update(a=first, b=second)
        server = serve(app.Handler)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/#{app.TOKEN}")
                page.wait_for_selector("#dlg[open]")
                page.evaluate(f"window.kindUnderTest = '{kind}'")
                work(page, first, second)
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            app.SESSIONS.clear()
            first.close()
            second.close()

    def check_structure(self, page, first, second, extra):
        for s, statements in ((first, [*REFERENCE, *extra]), (second, LATE)):
            for statement in statements:
                s.run(statement)
        found = page.evaluate(COMPARE, ["a", "b"])
        labels = sorted({(line[0], line[1].split(" · ")[-1].split(".")[-1]) for line in found["lines"]})
        for expected in [("Colonne absente de B", "email"), ("Colonne absente de B", "actif"),
                         ("Table absente de B", "avis"), ("Index différent", "ix_ville"),
                         ("Index absent de B", "ux_email"), ("Index en trop dans B", "ix_trop"),
                         ("NOT NULL différent", "nom"), ("Valeur par défaut différente", "ville"),
                         ("Vue absente de B", "v_clients"), ("Vue absente de B", "a_noms"),
                         ("Vue différente", "v_jours"), ("Vue en trop dans B", "v_trop")]:
            self.assertIn(expected, labels)
        self.assertNotIn("autre_nom", [name for _, name in labels])
        if extra:
            self.assertIn(("Clé étrangère absente de B", "fk_client"), labels)
            self.assertIn(("Contrainte CHECK absente de B", "ck_jour"), labels)
        script = activate(found["script"])
        second.run(script)
        left = page.evaluate(COMPARE, ["a", "b"])["lines"]
        if first.kind == "sqlite":  # SQLite ne sait pas changer ces règles sans reconstruire la table
            self.assertEqual([line[1] for line in left], ["main.clients.nom", "main.clients.ville"], script)
            left = []
        self.assertEqual(left, [], script)

    def check_data(self, page, first, second, words):
        for s, statements in ((first, [*DATA_TABLES, *DATA_A]), (second, [*DATA_TABLES, *DATA_B])):
            for statement in statements:
                text = statement.format(**words)
                if s.kind != "mysql":  # seul MySQL traite « \\ » comme un échappement
                    text = text.replace("\\\\", "\\")
                s.run(text)
        found = page.evaluate(SYNC, ["a", "b", TABLES])
        counts = {n: (r["counts"]["added"], r["counts"]["removed"], r["counts"]["changed"])
                  for n, r in found["results"].items()}
        self.assertEqual(counts, {"parents": (1, 1, 1), "enfants": (2, 1, 1), "journal": (2, 1, 0)})
        changed = found["results"]["parents"]["changed"][0]
        self.assertEqual(sorted(c[0] for c in changed["columns"]), ["actif", "brut", "nom"])
        script = found["script"]
        # Tel quel, le script ne supprime rien, même quand une valeur à supprimer tient sur deux lignes.
        second.run(script)
        left = page.evaluate(SYNC, ["a", "b", TABLES])["results"]
        self.assertEqual({n: (r["counts"]["added"], r["counts"]["removed"], r["counts"]["changed"])
                          for n, r in left.items()},
                         {"parents": (0, 1, 0), "enfants": (0, 1, 0), "journal": (0, 1, 0)}, script)
        # Suppressions activées après relecture : les deux bases deviennent identiques.
        # (B n'a plus que les lignes en trop : son script ne contient que des DELETE.)
        deletions = page.evaluate(SYNC, ["a", "b", TABLES])["script"]
        second.run(activate(deletions))
        final = page.evaluate(SYNC, ["a", "b", TABLES])
        self.assertEqual([(r["counts"]["added"], r["counts"]["removed"], r["counts"]["changed"])
                          for r in final["results"].values()], [(0, 0, 0)] * 3, deletions)
        self.assertEqual(final["script"], "")

    def check(self, kind, pairs, extra=(), **words):
        with self.subTest("structure"):
            self.on_page(kind, *pairs[0], lambda p, a, b: self.check_structure(p, a, b, extra))
        with self.subTest("données"):
            self.on_page(kind, *pairs[1], lambda p, a, b: self.check_data(p, a, b, words))

    def test_sqlite(self):
        pairs = [[{"kind": "sqlite", "database": str(database()) + suffix, "create": True} for suffix in ("a", "b")]
                 for _ in range(2)]
        self.check("sqlite", pairs, serial="integer PRIMARY KEY", moment="timestamp", blob="blob",
                   bytes="X'00ff'")

    def server(self, base, admin_database):
        admin = app.Session({**base, "database": admin_database})
        names = ("cmp_a", "cmp_b", "data_a", "data_b")
        for name in names:
            admin.run(f"DROP DATABASE IF EXISTS {name}")
            admin.run(f"CREATE DATABASE {name}")
        admin.close()
        return [[{**base, "database": n} for n in names[:2]], [{**base, "database": n} for n in names[2:]]]

    @unittest.skipUnless(PG, "SQLAI_PG_PORT non défini")
    def test_postgresql(self):
        base = {"kind": "postgresql", "host": "127.0.0.1", "port": PG, "user": "postgres",
                "password": os.environ.get("SQLAI_PG_PASSWORD", "")}
        self.check("postgresql", self.server(base, "postgres"), ALTERS, serial="serial PRIMARY KEY",
                   moment="timestamptz", blob="bytea", bytes="'\\x00ff'")

    @unittest.skipUnless(PG, "SQLAI_PG_PORT non défini")
    def test_postgresql_two_schemas(self):
        base = {"kind": "postgresql", "host": "127.0.0.1", "port": PG, "user": "postgres",
                "password": os.environ.get("SQLAI_PG_PASSWORD", "")}

        def work(page, first, second):
            for s, value in ((first, 1), (second, 2)):
                s.run("CREATE TABLE t(id int PRIMARY KEY, v int); INSERT INTO t VALUES (1, 0);"
                      f"CREATE SCHEMA ventes; CREATE TABLE ventes.t(id int PRIMARY KEY, v int);"
                      f"INSERT INTO ventes.t VALUES (1, {value})")
            first.run("CREATE TABLE ventes.seule(id int)")
            second.run("CREATE TABLE seule(id int)")  # même nom, autre schéma : pas la même table
            found = page.evaluate("""async () => {
              for (const [id, name] of [['a', 'A'], ['b', 'B']]) conns.set(id, {cfg:{name, kind:'postgresql'}, schema:await api('schema', {id})});
              const out = {};
              for (const e of tableEntries(['a', 'b'], ['t', 'seule']))
                out[e.label] = await api('data_table', {id:'a', target:'b', table:e.name, schema:e.schema});
              return out;
            }""")
            self.assertEqual(sorted(found), ["seule", "t", "ventes.seule", "ventes.t"])
            self.assertEqual(found["t"]["counts"]["changed"], 0)
            self.assertEqual(found["ventes.t"]["counts"]["changed"], 1)
            self.assertIn("skipped", found["seule"])
            self.assertIn("skipped", found["ventes.seule"])

        self.on_page("postgresql", *self.server(base, "postgres")[1], work)

    @unittest.skipUnless(MY, "SQLAI_MY_PORT non défini")
    def test_mariadb(self):
        base = {"kind": "mysql", "host": "127.0.0.1", "port": MY, "user": os.environ.get("SQLAI_MY_USER", "u"),
                "password": os.environ.get("SQLAI_MY_PASSWORD", "p")}
        self.check("mysql", self.server(base, "test_a"), ALTERS, serial="int AUTO_INCREMENT PRIMARY KEY",
                   moment="datetime", blob="blob", bytes="X'00ff'")


if __name__ == "__main__":
    unittest.main()
