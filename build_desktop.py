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
for module in ("psycopg", "psycopg_binary", "pymysql", "redis", "pymongo", "bson", "cryptography", "keyring"):
    try:
        __import__(module)
        drivers += ["--collect-submodules", module]
    except ImportError:
        print("Pilote absent, non inclus :", module)

drivers += ["--collect-data", "certifi"]
icon = here / "icons" / ("icon.icns" if sys.platform == "darwin" else "icon.ico")
drivers += ["--icon", str(icon)]

app = [str(here / "desktop.py"), "--name", "SQLai", "--noconfirm", *drivers]
for name in ("index.html", "lot1.js", "lot2.js", "lot3.js", "ai.js", "lot4.js", "lot5.js", "lot6.js"):
    app += ["--add-data", f"{here / name}{os.pathsep}."]
if sys.platform == "win32":
    app += ["--onefile", "--windowed"]
elif sys.platform == "darwin":
    app += ["--windowed"]          # produit SQLai.app
else:
    app += ["--onefile"]           # ouvre le navigateur, Ctrl+C pour quitter
PyInstaller.__main__.run(app)
PyInstaller.__main__.run([str(here / "mcp_server.py"), "--name", "sqlai-mcp",
                          "--noconfirm", "--onefile", "--console", *drivers])
if sys.platform == "darwin":       # le serveur MCP est rangé à côté du programme, dans l'application
    (here / "dist/sqlai-mcp").rename(here / "dist/SQLai.app/Contents/MacOS/sqlai-mcp")
    os.system("codesign --force --deep --sign - dist/SQLai.app")
