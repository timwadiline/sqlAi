"""Construit les exécutables pour le système courant.

    pip install -r requirements.txt pyinstaller      (+ pywebview sous Windows et macOS)
    python build_desktop.py                          résultat dans dist/
"""
import os
import sys
from pathlib import Path

import PyInstaller.__main__

here = Path(__file__).resolve().parent
os.chdir(here)

drivers = []
for module in ("psycopg", "psycopg_binary", "pymysql", "redis", "pymongo", "bson", "cryptography"):
    try:
        __import__(module)
        drivers += ["--collect-submodules", module]
    except ImportError:
        print("Pilote absent, non inclus :", module)

app = [str(here / "desktop.py"), "--name", "SQL-Atelier", "--noconfirm", *drivers]
for name in ("index.html", "lot1.js", "lot2.js", "lot3.js"):
    app += ["--add-data", f"{here / name}{os.pathsep}."]
if sys.platform == "win32":
    app += ["--onefile", "--windowed"]
elif sys.platform == "darwin":
    app += ["--windowed"]          # produit SQL-Atelier.app
else:
    app += ["--onefile"]           # ouvre le navigateur, Ctrl+C pour quitter
PyInstaller.__main__.run(app)
PyInstaller.__main__.run([str(here / "mcp_server.py"), "--name", "sql-atelier-mcp",
                          "--noconfirm", "--onefile", "--console", *drivers])
if sys.platform == "darwin":       # le serveur MCP est rangé à côté du programme, dans l'application
    (here / "dist/sql-atelier-mcp").rename(here / "dist/SQL-Atelier.app/Contents/MacOS/sql-atelier-mcp")
    os.system("codesign --force --deep --sign - dist/SQL-Atelier.app")
