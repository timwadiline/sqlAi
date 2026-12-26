"""Outils communs : import du projet, dossier personnel jetable, base d'exemple."""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Playwright cherche ses navigateurs dans le dossier personnel : retenir le vrai avant de le remplacer.
# (Sous Windows, il utilise LOCALAPPDATA, que les tests ne modifient pas.)
if sys.platform != "win32":
    cache = "Library/Caches" if sys.platform == "darwin" else ".cache"
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / cache / "ms-playwright"))
HOME = Path(tempfile.mkdtemp(prefix="sqlai-tests-"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(HOME)  # ne jamais toucher aux vrais réglages
for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(name, None)
sys.path.insert(0, str(ROOT))

import app  # noqa: E402

app.load_features()


def database():
    path = Path(tempfile.mkstemp(suffix=".db", dir=HOME)[1])
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE clients(id INTEGER PRIMARY KEY, nom TEXT, ville TEXT);
        CREATE TABLE commandes(id INTEGER PRIMARY KEY, client_id INTEGER REFERENCES clients(id), total REAL);
        INSERT INTO clients VALUES(1,'Alice','Lyon'),(2,'SECRET-LIGNE','Paris');
        INSERT INTO commandes VALUES(1,1,10),(2,2,20),(3,1,5);
    """)
    db.commit()
    db.close()
    return path


def session(**options):
    return app.Session({"kind": "sqlite", "database": str(database()), "name": "test", **options})


def rows(s, sql):
    return s.run(sql)["results"][0]["rows"]
