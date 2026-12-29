#!/usr/bin/env python3
"""SQLai : client SQL local pour SQLite, PostgreSQL et MySQL/MariaDB."""
import argparse
import datetime
import json
import math
import os
import secrets
import sqlite3
import sys
import threading
import time
import uuid
import webbrowser
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = Path.home() / ".sqlai.json"
OLD_CONFIG = Path.home() / ".sql-atelier.json"  # ancien nom du projet
TOKEN = secrets.token_urlsafe(24)
SESSIONS = {}
KINDS = ("sqlite", "postgresql", "mysql", "redshift", "redis", "mongodb",
         "opensearch", "elasticsearch")
GLOBAL_ACTIONS, SESSION_ACTIONS = {}, {}


def cell(value):
    """Convertit une valeur SQL en valeur JSON sans perte de précision."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value if abs(value) < 2**53 else str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "0x" + bytes(value).hex()
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    return str(value)


def split_sqlite(sql):
    """Découpe un script SQLite en instructions complètes."""
    statements, buffer = [], ""
    for part in sql.split(";"):
        buffer += part + ";"
        if sqlite3.complete_statement(buffer):
            if buffer.strip(" \t\r\n;"):
                statements.append(buffer.strip())
            buffer = ""
    rest = buffer[:-1].strip()  # retire le ";" ajouté ci-dessus
    if rest:
        statements.append(rest)
    return statements


def read_result(cursor, limit):
    if cursor.description is None:
        count = cursor.rowcount
        return {"columns": [], "rows": [], "affected": count if count >= 0 else None}
    rows = cursor.fetchmany(limit + 1) if limit else cursor.fetchall()
    truncated = bool(limit) and len(rows) > limit
    if truncated:
        rows = rows[:limit]
    return {
        "columns": [d[0] for d in cursor.description],
        "rows": [[cell(v) for v in row] for row in rows],
        "truncated": truncated,
    }


class Session:
    def __init__(self, cfg):
        self.cfg = cfg
        self.kind = cfg["kind"]
        self.readonly = bool(cfg.get("readonly"))
        self.lock = threading.Lock()
        self.tunnel = None
        if cfg.get("ssh_host") and self.kind != "sqlite":
            import advanced
            self.tunnel = advanced.open_tunnel(cfg)
        try:
            self.conn = self.open()
        except BaseException:
            self.stop_tunnel()
            raise

    def stop_tunnel(self):
        if self.tunnel:
            self.tunnel[0].kill()
            self.tunnel[0].wait()

    def open(self, multi=True):
        c = self.cfg
        if self.tunnel:
            c = {**c, "host": "127.0.0.1", "port": self.tunnel[1]}
        if self.kind == "sqlite":
            path = Path(c.get("database") or "").expanduser().resolve()
            if not c.get("database"):
                raise ValueError("Indiquez le chemin du fichier SQLite.")
            if not path.is_file() and not c.get("create"):
                raise ValueError(f"Fichier introuvable : {path}")
            mode = "ro" if self.readonly else "rwc"
            conn = sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True,
                                   check_same_thread=False, isolation_level=None)
            conn.execute("PRAGMA schema_version")  # échoue si ce n'est pas une base
            return conn
        if self.kind == "postgresql":
            try:
                import psycopg
            except ImportError:
                raise ValueError("Pilote manquant : pip install 'psycopg[binary]'")
            conn = psycopg.connect(
                host=c.get("host") or "localhost", port=int(c.get("port") or 5432),
                user=c.get("user") or None, password=c.get("password") or None,
                dbname=c.get("database") or None, connect_timeout=10,
                sslmode=c.get("sslmode") or "prefer", autocommit=True)
            if self.readonly:
                conn.execute("SET default_transaction_read_only = on")
            return conn
        if self.kind == "mysql":
            try:
                import pymysql
                from pymysql.constants import CLIENT
            except ImportError:
                raise ValueError("Pilote manquant : pip install pymysql")
            options = {}
            if c.get("sslmode") == "require":
                options["ssl"] = {"check_hostname": False}
            conn = pymysql.connect(
                host=c.get("host") or "localhost", port=int(c.get("port") or 3306),
                user=c.get("user") or None, password=c.get("password") or "",
                database=c.get("database") or None, connect_timeout=10,
                charset="utf8mb4", autocommit=True,
                client_flag=CLIENT.MULTI_STATEMENTS if multi else 0, **options)
            if self.readonly:
                with conn.cursor() as cur:
                    cur.execute("SET SESSION TRANSACTION READ ONLY")
            return conn
        raise ValueError("Type de base inconnu.")

    def close(self):
        try:
            self.conn.close()
        finally:
            self.stop_tunnel()

    def ensure_open(self):
        lost = (self.kind == "postgresql" and self.conn.closed) or (
            self.kind == "mysql" and not self.conn.open)
        if lost:
            self.conn = self.open()

    def run(self, sql, limit=500, timeout=30):
        if not self.lock.acquire(blocking=False):
            raise ValueError("Une requête est déjà en cours sur cette connexion.")
        try:
            self.ensure_open()
            start = time.perf_counter()
            results = getattr(self, "run_" + self.kind)(sql, limit, timeout)
            return {"results": results,
                    "ms": round((time.perf_counter() - start) * 1000, 1)}
        finally:
            self.lock.release()

    def run_sqlite(self, sql, limit, timeout):
        deadline = time.monotonic() + timeout if timeout else None
        if deadline:
            self.conn.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
        try:
            results = []
            for statement in split_sqlite(sql):
                cur = self.conn.execute(statement)
                try:
                    results.append(read_result(cur, limit))
                finally:
                    cur.close()
            return results
        finally:
            self.conn.set_progress_handler(None, 0)

    def run_postgresql(self, sql, limit, timeout):
        with self.conn.cursor() as cur:
            if self.conn.info.transaction_status.name != "INERROR":
                cur.execute(f"SET statement_timeout = {int(timeout * 1000)}")
            cur.execute(sql)
            results = [read_result(cur, limit)]
            while cur.nextset():
                results.append(read_result(cur, limit))
            return results

    def run_mysql(self, sql, limit, timeout):
        with self.conn.cursor() as cur:
            # MySQL et MariaDB n'ont pas la même variable de délai.
            mariadb = "mariadb" in self.conn.get_server_info().lower()
            cur.execute(f"SET SESSION max_statement_time = {float(timeout)}" if mariadb
                        else f"SET SESSION max_execution_time = {int(timeout * 1000)}")
            cur.execute(sql)
            results = [read_result(cur, limit)]
            while cur.nextset():
                results.append(read_result(cur, limit))
            return results

    def cancel(self):
        if not self.lock.locked():
            return
        if self.kind == "sqlite":
            self.conn.interrupt()
        elif self.kind == "postgresql":
            self.conn.cancel()
        else:
            killer = self.open()
            try:
                with killer.cursor() as cur:
                    cur.execute(f"KILL QUERY {int(self.conn.thread_id())}")
            finally:
                killer.close()

    def update(self, data):
        """Modifie une cellule d'une table, identifiée par sa clé primaire."""
        if self.readonly:
            raise ValueError("Connexion en lecture seule.")
        table = next((t for t in self.schema()
                      if t["schema"] == data["schema"] and t["name"] == data["table"]), None)
        if not table or table["type"] != "table":
            raise ValueError("Seules les tables sont modifiables.")
        columns = {c["name"] for c in table["columns"]}
        keys = [c["name"] for c in table["columns"] if c["pk"]]
        if data["column"] not in columns or not keys or set(data["key"]) != set(keys):
            raise ValueError("Modification impossible sans clé primaire complète.")

        def quote(name):
            mark = "`" if self.kind == "mysql" else '"'
            name = name.replace(mark, mark * 2)
            if self.kind != "sqlite":
                name = name.replace("%", "%%")  # "%" est réservé par les pilotes
            return mark + name + mark

        hold = "?" if self.kind == "sqlite" else "%s"
        target = quote(table["name"])
        if self.kind != "sqlite":
            target = quote(table["schema"]) + "." + target
        sql = (f"UPDATE {target} SET {quote(data['column'])} = {hold} WHERE "
               + " AND ".join(f"{quote(k)} = {hold}" for k in keys))
        values = [data["value"]] + [data["key"][k] for k in keys]
        if not self.lock.acquire(blocking=False):
            raise ValueError("Une requête est déjà en cours sur cette connexion.")
        try:
            self.ensure_open()
            cur = self.conn.cursor()
            try:
                cur.execute(sql, values)
                if cur.rowcount != 1:
                    raise ValueError("Aucune ligne modifiée : actualisez la table.")
            finally:
                cur.close()
        finally:
            self.lock.release()

    def schema(self):
        if self.kind == "sqlite":
            sql = """SELECT 'main', m.name, m.type, p.name, p.type, p.pk
                     FROM sqlite_master m JOIN pragma_table_info(m.name) p
                     WHERE m.type IN ('table','view') AND m.name NOT LIKE 'sqlite_%'
                     ORDER BY m.name, p.cid"""
        elif self.kind == "postgresql":
            sql = """SELECT n.nspname, c.relname,
                       CASE WHEN c.relkind IN ('v','m') THEN 'view' ELSE 'table' END,
                       a.attname, format_type(a.atttypid, a.atttypmod),
                       COALESCE(a.attnum = ANY(i.indkey), false)
                     FROM pg_class c
                     JOIN pg_namespace n ON n.oid = c.relnamespace
                     JOIN pg_attribute a ON a.attrelid = c.oid
                       AND a.attnum > 0 AND NOT a.attisdropped
                     LEFT JOIN pg_index i ON i.indrelid = c.oid AND i.indisprimary
                     WHERE c.relkind IN ('r','p','v','m','f')
                       AND n.nspname NOT IN ('pg_catalog','information_schema')
                       AND n.nspname NOT LIKE 'pg_toast%'
                     ORDER BY 1, 2, a.attnum"""
        else:
            sql = """SELECT c.table_schema, c.table_name,
                       IF(t.table_type = 'VIEW', 'view', 'table'),
                       c.column_name, c.column_type, c.column_key = 'PRI'
                     FROM information_schema.columns c
                     JOIN information_schema.tables t USING (table_schema, table_name)
                     WHERE c.table_schema NOT IN
                       ('mysql','information_schema','performance_schema','sys')
                     ORDER BY c.table_schema, c.table_name, c.ordinal_position"""
        tables = {}
        for schema, table, kind, column, ctype, pk in self.run(sql, 0, 30)["results"][0]["rows"]:
            entry = tables.setdefault((schema, table), {
                "schema": schema, "name": table, "type": kind, "columns": []})
            entry["columns"].append({"name": column, "type": ctype, "pk": bool(pk)})
        return list(tables.values())


def load_saved():
    try:
        return json.loads((CONFIG if CONFIG.exists() else OLD_CONFIG).read_text("utf-8"))
    except (OSError, ValueError):
        return []


def store(saved):
    fd = os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(saved, handle, indent=2, ensure_ascii=False)


def api(action, data):
    if action in GLOBAL_ACTIONS:
        return GLOBAL_ACTIONS[action](data)
    if action == "saved":
        return load_saved()
    if action == "connect":
        previous = SESSIONS.get(data.get("reuse"))
        data = {k: v for k, v in data.items() if k != "reuse"}
        # Modification : mot de passe laissé vide = l'ancien, mais jamais envoyé vers un autre serveur.
        same = ("kind", "host", "port", "user", "sslmode", "ssl_ca", "ssh_host", "ssh_port", "ssh_user")
        if previous and not data.get("password") and all(
                str(data.get(k) or "") == str(previous.request.get(k) or "") for k in same):
            data["password"] = previous.request.get("password", "")
        import engines
        import extras
        data = extras.vault_fill(data)
        session = engines.make_session(data)
        session.request = data
        warning = ""
        try:
            extras.vault_store(data)
        except Exception as error:  # la connexion est bonne : signaler seulement
            warning = f"Mot de passe non mémorisé : {error}"
        sid = uuid.uuid4().hex
        SESSIONS[sid] = session
        if data.get("save"):
            # Le mot de passe n'est jamais écrit sur le disque.
            entry = {k: v for k, v in data.items() if k not in ("password", "save", "create")}
            store([s for s in load_saved() if s.get("name") != entry.get("name")] + [entry])
        return {"id": sid, "warning": warning}
    if action == "forget":
        import extras
        for profile in load_saved():
            if profile.get("name") == data.get("name") and profile.get("vault"):
                extras.vault_forget(profile)
        store([s for s in load_saved() if s.get("name") != data.get("name")])
        return {}
    session = SESSIONS.get(data.get("id"))
    if session is None:
        raise ValueError("Connexion fermée. Reconnectez-vous.")
    if action in SESSION_ACTIONS:
        return SESSION_ACTIONS[action](session, data)
    if action == "query":
        return session.run(data["sql"], max(0, int(data.get("limit", 500))),
                           max(0, float(data.get("timeout", 30))))
    if action == "update":
        session.update(data)
        return {}
    if action == "schema":
        return session.schema()
    if action == "cancel":
        session.cancel()
        return {}
    if action == "disconnect":
        import extras
        extras.abandon(session)
        session.cancel()
        with session.lock:
            session.close()
        SESSIONS.pop(data["id"], None)
        return {}
    raise ValueError("Action inconnue.")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if not getattr(self.server, "embed", False):
            self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def local_host(self):
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def do_GET(self):
        name = self.path.split("?")[0].lstrip("/") or "index.html"
        static = {"index.html": "text/html", **{f.name: "text/javascript" for f in ROOT.glob("*.js")}}
        if not self.local_host() or name not in static:
            return self.reply(404, b"{}")
        self.reply(200, (ROOT / name).read_bytes(), static[name])

    def do_POST(self):
        token = self.headers.get("X-Token", "")
        if not self.local_host() or not secrets.compare_digest(token.encode(), TOKEN.encode()):
            return self.reply(403, b'{"error":"Acces refuse : rouvrez l\'adresse affichee au lancement."}')
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
            result, status = api(self.path.removeprefix("/api/"), data), 200
        except Exception as error:  # l'erreur SQL doit remonter à l'interface
            result, status = {"error": str(error) or type(error).__name__}, 400
        self.reply(status, json.dumps(result, ensure_ascii=False).encode("utf-8", "replace"))


def load_features():
    sys.modules.setdefault("app", sys.modules[__name__])
    import advanced
    import ai
    import compare
    import engines
    import extras
    import features
    GLOBAL_ACTIONS.update(features.GLOBAL)
    SESSION_ACTIONS.update(features.SESSION)
    SESSION_ACTIONS.update(advanced.SESSION)
    SESSION_ACTIONS.update(engines.SESSION)
    GLOBAL_ACTIONS.update(ai.GLOBAL)
    SESSION_ACTIONS.update(ai.SESSION)
    GLOBAL_ACTIONS.update(extras.GLOBAL)
    SESSION_ACTIONS.update(extras.SESSION)
    SESSION_ACTIONS.update(compare.SESSION)


def main():
    load_features()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--embed", action="store_true", help="autorise l'affichage dans VS Code")
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.embed = args.embed
    url = f"http://127.0.0.1:{server.server_address[1]}/#{TOKEN}"
    print(f"SQLai : {url}\nCtrl+C pour arrêter.", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
