"""Lot 2 : relations, plans d'exécution, tunnel SSH, sauvegarde et restauration."""
import base64
import datetime
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

import app
from features import quote

BACKUPS = Path.home() / "sql-atelier-backups"


def rows_of(session, sql):
    return session.run(sql, 0, 30)["results"][0]["rows"]


def sql_only(session):
    if session.kind not in ("sqlite", "postgresql", "mysql") or getattr(session, "redshift", False):
        raise ValueError("Fonction non disponible pour ce moteur.")


def relations(session, data):
    sql_only(session)
    if session.kind == "sqlite":
        sql = """SELECT 'main', m.name, f."from", 'main', f."table", f."to"
                 FROM sqlite_master m JOIN pragma_foreign_key_list(m.name) f WHERE m.type='table'"""
    elif session.kind == "postgresql":
        sql = """SELECT n.nspname, c.relname, a.attname, fn.nspname, f.relname, fa.attname
                 FROM pg_constraint k
                 JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace
                 JOIN pg_class f ON f.oid=k.confrelid JOIN pg_namespace fn ON fn.oid=f.relnamespace
                 CROSS JOIN LATERAL generate_subscripts(k.conkey, 1) i
                 JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.conkey[i]
                 JOIN pg_attribute fa ON fa.attrelid=f.oid AND fa.attnum=k.confkey[i]
                 WHERE k.contype='f'"""
    else:
        sql = """SELECT table_schema, table_name, column_name, referenced_table_schema,
                        referenced_table_name, referenced_column_name
                 FROM information_schema.key_column_usage
                 WHERE referenced_table_name IS NOT NULL"""
    keys = ("schema", "table", "column", "ref_schema", "ref_table", "ref_column")
    return [dict(zip(keys, row)) for row in rows_of(session, sql)]


def node(label, detail="", children=None):
    return {"label": label, "detail": detail, "children": children or []}


def walk(key, value):
    """Arbre générique pour les plans JSON de MySQL et MariaDB."""
    if isinstance(value, list):
        return node(key, "", [walk(str(i + 1), v) for i, v in enumerate(value)])
    scalars = {k: v for k, v in value.items() if not isinstance(v, (dict, list))} \
        if isinstance(value, dict) else {"valeur": value}
    children = [walk(k, v) for k, v in value.items()
                if isinstance(v, dict) or (isinstance(v, list) and v and isinstance(v[0], dict))] \
        if isinstance(value, dict) else []
    if isinstance(value, dict):
        scalars.update({k: ", ".join(map(str, v)) for k, v in value.items()
                        if isinstance(v, list) and v and not isinstance(v[0], (dict, list))})
    name = scalars.pop("table_name", None)
    return node(f"{key} : {name}" if name else key,
                " · ".join(f"{k}={v}" for k, v in scalars.items()), children)


def pg_node(plan):
    label = plan["Node Type"] + (f" : {plan['Relation Name']}" if "Relation Name" in plan else "")
    detail = f"coût={plan.get('Total Cost')} · lignes={plan.get('Plan Rows')}"
    for key in ("Index Name", "Index Cond", "Filter", "Hash Cond", "Join Filter", "Sort Key"):
        if key in plan:
            detail += f" · {key}={plan[key]}"
    return node(label, detail, [pg_node(p) for p in plan.get("Plans", [])])


def plan(session, data):
    """Plan sans exécution. Une seule instruction : le reste du texte ne doit jamais s'exécuter."""
    sql_only(session)
    sql = data["sql"].strip().rstrip(";")
    if session.kind == "sqlite":
        with session.lock:
            found = session.conn.execute("EXPLAIN QUERY PLAN " + sql).fetchall()
        root = node("Requête")
        nodes = {0: root}
        for ident, parent, _, detail in found:
            nodes[ident] = node(detail)
            nodes.get(parent, root)["children"].append(nodes[ident])
        return root
    if session.kind == "postgresql":
        with session.lock:
            session.ensure_open()
            with session.conn.cursor() as cur:
                # prepare=True impose le protocole qui refuse plusieurs instructions.
                cur.execute("EXPLAIN (FORMAT JSON) " + sql, prepare=True)
                value = cur.fetchone()[0]
        value = json.loads(value) if isinstance(value, str) else value
        return pg_node(value[0]["Plan"])
    single = session.open(multi=False)
    try:
        with single.cursor() as cur:
            cur.execute("EXPLAIN FORMAT=JSON " + sql)
            value = json.loads(cur.fetchone()[0])
    finally:
        single.close()
    return walk("Requête", value)


def open_tunnel(cfg):
    """Tunnel avec le client ssh du système (clé ou agent, jamais de mot de passe)."""
    host, user = cfg["ssh_host"], cfg.get("ssh_user") or ""
    if host.startswith("-") or user.startswith("-"):
        raise ValueError("Hôte ou utilisateur SSH invalide.")
    if not shutil.which("ssh"):
        raise ValueError("Le programme « ssh » est introuvable.")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        local = probe.getsockname()[1]
    remote = cfg.get("host") or "localhost"
    default = 5432 if cfg["kind"] == "postgresql" else 3306
    command = ["ssh", "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
               "-o", "ServerAliveInterval=30", "-p", str(int(cfg.get("ssh_port") or 22)),
               "-L", f"127.0.0.1:{local}:{remote}:{int(cfg.get('port') or default)}"]
    if cfg.get("ssh_key"):
        command += ["-i", os.path.expanduser(cfg["ssh_key"])]
    command.append(f"{user}@{host}" if user else host)
    errors = tempfile.TemporaryFile()
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stderr=errors)
    for _ in range(150):
        if process.poll() is not None:
            break
        try:
            socket.create_connection(("127.0.0.1", local), 0.2).close()
            return process, local
        except OSError:
            time.sleep(0.1)
    process.kill()
    errors.seek(0)
    raise ValueError("Tunnel SSH impossible : " + (errors.read().decode(errors="replace").strip()
                     or "délai dépassé") + " (connectez-vous une fois avec ssh pour accepter l'hôte).")


def tool(*names):
    for name in names:
        if shutil.which(name):
            return name
    raise ValueError(f"Outil introuvable : {names[0]}. Installez les outils clients de la base.")


def client_command(session, mode):
    c = session.cfg
    host = "127.0.0.1" if session.tunnel else c.get("host") or "localhost"
    port = str(session.tunnel[1] if session.tunnel else
               c.get("port") or (5432 if session.kind == "postgresql" else 3306))
    env = dict(os.environ)
    if session.kind == "postgresql":
        env["PGPASSWORD"] = c.get("password") or ""
        if c.get("sslmode"):
            env["PGSSLMODE"] = c["sslmode"]
        base = [tool("pg_dump" if mode == "dump" else "psql"), "-h", host, "-p", port, "-w"]
        if c.get("user"):
            base += ["-U", c["user"]]
        base.append("--dbname=" + session.conn.info.dbname)
        base += ["--clean", "--if-exists", "--no-owner"] if mode == "dump" else \
            ["-X", "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction"]
    else:
        env["MYSQL_PWD"] = c.get("password") or ""
        if not c.get("database"):
            raise ValueError("Indiquez la base dans la connexion pour la sauvegarder.")
        names = ("mysqldump", "mariadb-dump") if mode == "dump" else ("mysql", "mariadb")
        base = [tool(*names), "-h", host, "-P", port, "--protocol=tcp"]
        if c.get("user"):
            base += ["-u", c["user"]]
        if mode == "dump":
            base += ["--single-transaction", "--routines"]
        base += ["--", c["database"]]
    return base, env


def execute(command, env, **streams):
    done = subprocess.run(command, env=env, stderr=subprocess.PIPE, timeout=3600, **streams)
    if done.returncode:
        raise ValueError(done.stderr.decode(errors="replace").strip()[-1500:])


def backup(session, data):
    sql_only(session)
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    name = "".join(ch if ch.isalnum() else "-" for ch in session.cfg.get("name") or session.kind)
    path = BACKUPS / f"{name}-{datetime.datetime.now():%Y%m%d-%H%M%S-%f}.{'db' if session.kind == 'sqlite' else 'sql'}"
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        if session.kind == "sqlite":
            copy = sqlite3.connect(path)
            try:
                with session.lock:
                    session.conn.backup(copy)
            finally:
                copy.close()
        else:
            command, env = client_command(session, "dump")
            with open(path, "wb") as out:
                execute(command, env, stdout=out)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return {"path": str(path), "size": path.stat().st_size}


def restore(session, data):
    sql_only(session)
    if session.readonly:
        raise ValueError("Connexion en lecture seule.")
    content = base64.b64decode(data["content"])
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "restore"
        source.write_bytes(content)
        safety = backup(session, {})["path"]  # filet de sécurité avant d'écraser
        if session.kind == "sqlite":
            if not content.startswith(b"SQLite format 3\0"):
                raise ValueError("Ce fichier n'est pas une sauvegarde SQLite (.db).")
            copy = sqlite3.connect(source)
            try:
                if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("La sauvegarde est endommagée.")
                with session.lock:
                    copy.backup(session.conn)
            finally:
                copy.close()
        else:
            command, env = client_command(session, "restore")
            with open(source, "rb") as stream:
                execute(command, env, stdin=stream, stdout=subprocess.DEVNULL)
    return {"safety": safety}


SESSION = {"relations": relations, "plan": plan, "backup": backup, "restore": restore}
