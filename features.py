"""Lot 1 : gestion des lignes, import, export Excel, test de connexion, profils."""
import base64
import csv
import io
import json
import re
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path
from xml.sax.saxutils import escape

import app


def quote(session, name, params=True):
    mark = "`" if session.kind == "mysql" else '"'
    name = name.replace(mark, mark * 2)
    if params and session.kind != "sqlite":
        name = name.replace("%", "%%")
    return mark + name + mark


def find_table(session, data):
    table = next((t for t in session.schema()
                  if t["schema"] == data["schema"] and t["name"] == data["table"]), None)
    if not table or table["type"] != "table":
        raise ValueError("Seules les tables sont modifiables.")
    return table


def target(session, table):
    prefix = "" if session.kind == "sqlite" else quote(session, table["schema"]) + "."
    return prefix + quote(session, table["name"])


def in_transaction(session):
    if session.kind == "sqlite":
        return session.conn.in_transaction
    if session.kind == "postgresql":
        return session.conn.info.transaction_status.name != "IDLE"
    session.conn.ping(reconnect=False)
    return bool(session.conn.server_status & 1)


@contextmanager
def atomic(session):
    """Tout ou rien, y compris à l'intérieur d'une transaction ouverte par l'utilisateur."""
    if session.readonly:
        raise ValueError("Connexion en lecture seule.")
    if not session.lock.acquire(blocking=False):
        raise ValueError("Une requête est déjà en cours sur cette connexion.")
    try:
        session.ensure_open()
        nested = in_transaction(session)
        cur = session.conn.cursor()
        try:
            cur.execute("SAVEPOINT atelier" if nested else "BEGIN")
            try:
                yield cur
                cur.execute("RELEASE SAVEPOINT atelier" if nested else "COMMIT")
            except BaseException:
                cur.execute("ROLLBACK TO SAVEPOINT atelier" if nested else "ROLLBACK")
                raise
        finally:
            cur.close()
    finally:
        session.lock.release()


def insert_sql(session, table, columns):
    known = {c["name"] for c in table["columns"]}
    unknown = [c for c in columns if c not in known]
    if unknown or not columns:
        raise ValueError("Colonnes inconnues : " + ", ".join(unknown) if unknown
                         else "Aucune valeur à insérer.")
    hold = "?" if session.kind == "sqlite" else "%s"
    return (f"INSERT INTO {target(session, table)} "
            f"({', '.join(quote(session, c) for c in columns)}) "
            f"VALUES ({', '.join([hold] * len(columns))})")


def insert_row(session, data):
    table = find_table(session, data)
    values = data["values"]
    if not values:
        empty = "() VALUES ()" if session.kind == "mysql" else "DEFAULT VALUES"
        sql = f"INSERT INTO {target(session, table)} {empty}".replace("%%", "%")
    else:
        sql = insert_sql(session, table, list(values))
    with atomic(session) as cur:
        cur.execute(sql, list(values.values()) if values else None) if values else cur.execute(sql)
    return {"count": 1}


def delete_rows(session, data):
    table = find_table(session, data)
    keys = [c["name"] for c in table["columns"] if c["pk"]]
    if not keys or not data["keys"] or any(set(k) != set(keys) for k in data["keys"]):
        raise ValueError("Suppression impossible sans clé primaire complète.")
    hold = "?" if session.kind == "sqlite" else "%s"
    sql = (f"DELETE FROM {target(session, table)} WHERE "
           + " AND ".join(f"{quote(session, k)} = {hold}" for k in keys))
    with atomic(session) as cur:
        for key in data["keys"]:
            cur.execute(sql, [key[k] for k in keys])
            if cur.rowcount != 1:
                raise ValueError("Une ligne a disparu : rien n'a été supprimé. Actualisez.")
    return {"count": len(data["keys"])}


def parse_file(text, kind):
    text = text.lstrip("\ufeff")
    if kind == "json":
        items = json.loads(text)
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            raise ValueError("Le JSON doit être une liste d'objets.")
        columns = list(dict.fromkeys(k for item in items for k in item))
        rows = [[json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                 for v in (item.get(c) for c in columns)] for item in items]
        return columns, rows
    first = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=first.count)
    lines = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) if r]
    if len(lines) < 2:
        raise ValueError("Le fichier CSV doit avoir un en-tête et au moins une ligne.")
    columns = lines[0]
    for number, row in enumerate(lines[1:], 2):
        if len(row) != len(columns):
            raise ValueError(f"Ligne {number} : {len(row)} valeurs au lieu de {len(columns)}.")
    return columns, [[v if v != "" else None for v in row] for row in lines[1:]]


def import_file(session, data):
    table = find_table(session, data)
    columns, rows = parse_file(data["text"], data["format"])
    sql = insert_sql(session, table, columns)
    with atomic(session) as cur:
        for number, row in enumerate(rows, 1):
            try:
                cur.execute(sql, row)
            except Exception as error:
                raise ValueError(f"Enregistrement {number} : {error}. Rien n'a été importé.")
    return {"count": len(rows)}


def xlsx(data):
    def cell(value):
        if value is None:
            return "<c/>"
        if isinstance(value, bool):
            return f'<c t="b"><v>{int(value)}</v></c>'
        if isinstance(value, (int, float)):
            return f"<c><v>{value}</v></c>"
        text = re.sub("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", str(value))
        return f'<c t="inlineStr"><is><t xml:space="preserve">{escape(text[:32767])}</t></is></c>'

    rows = "".join(f"<row>{''.join(map(cell, r))}</row>" for r in [data["columns"], *data["rows"]])
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    files = {
        "[Content_Types].xml": f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="{kind}.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="{kind}.worksheet+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets><sheet name="Resultat" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{main}"><sheetData>{rows}</sheetData></worksheet>',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return {"data": base64.b64encode(out.getvalue()).decode()}


def test(data):
    import engines
    import extras
    data = extras.vault_fill(data)
    session = engines.make_session({**data, "create": False} if data.get("kind") == "sqlite" else data)
    session.close()
    return {}


PROFILE_KEYS = {"name", "kind", "env", "host", "port", "user", "database", "sslmode", "ssl_ca",
                "readonly", "color", "ssh_host", "ssh_port", "ssh_user", "ssh_key", "vault"}


def import_profiles(data):
    profiles = data.get("profiles")
    if not isinstance(profiles, list):
        raise ValueError("Fichier de profils invalide.")
    clean = [{k: v for k, v in p.items() if k in PROFILE_KEYS} for p in profiles
             if isinstance(p, dict) and isinstance(p.get("name"), str)
             and p.get("kind") in app.KINDS]
    names = {p["name"] for p in clean}
    app.store([s for s in app.load_saved() if s.get("name") not in names] + clean)
    return {"count": len(clean)}


def mcp_info(data):
    python, script = sys.executable, str(app.ROOT / "mcp_server.py")
    if getattr(sys, "frozen", False):  # exécutable : un second programme sert de serveur MCP
        suffix = ".exe" if sys.platform == "win32" else ""
        python, script = str(Path(sys.executable).with_name("sqlai-mcp" + suffix)), ""
    return {"python": python, "script": script,
            "names": [p["name"] for p in app.load_saved() if p.get("kind") in ("sqlite", "postgresql", "mysql")]}


def save_file(data):
    folder = Path.home() / "Downloads"
    folder.mkdir(exist_ok=True)
    name = Path(data["name"].replace("\\", "/")).name
    stem, suffix = Path(name).stem or "fichier", Path(name).suffix
    path, number = folder / name, 1
    while path.exists():
        path, number = folder / f"{stem}-{number}{suffix}", number + 1
    path.write_bytes(base64.b64decode(data["content"]))
    return {"path": str(path)}


GLOBAL = {"save_file": save_file, "mcp_info": mcp_info, "xlsx": xlsx, "test": test, "import_profiles": import_profiles}
SESSION = {"insert_row": insert_row, "delete_rows": delete_rows, "import_file": import_file}
