#!/usr/bin/env python3
"""Serveur MCP (stdio), lecture seule, pour les connexions SQL enregistrées dans SQLai.

    python mcp_server.py --allow "ma base" [--allow "autre"]
Mot de passe éventuel : variable d'environnement SQLAI_PASSWORD.
"""
import argparse
import json
import os
import re
import sys

import app
import advanced

ENGINES = ("sqlite", "postgresql", "mysql")
READ = re.compile(r"^\s*(?:(?:--[^\n]*\n|/\*.*?\*/)\s*)*(select|with|explain|show)\b", re.I | re.S)
TEXT = {"type": "string"}


def tool(name, description, **properties):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": list(properties)}}


TOOLS = [
    tool("list_connections", "Connexions autorisées"),
    tool("list_tables", "Tables d'une connexion", connection=TEXT),
    tool("describe_table", "Colonnes d'une table", connection=TEXT, table=TEXT),
    tool("run_query", "Une seule requête de lecture, 200 lignes au plus", connection=TEXT, sql=TEXT),
    tool("explain_query", "Plan d'exécution, sans exécuter", connection=TEXT, sql=TEXT),
]


def read_query(session, sql):
    if not READ.match(sql):
        raise ValueError("Seules les requêtes SELECT, WITH, EXPLAIN et SHOW sont acceptées.")
    if session.kind == "sqlite":  # execute() refuse plusieurs instructions, le fichier est ouvert en lecture seule
        cur = session.conn.execute(sql)
        return app.read_result(cur, 200)
    if session.kind == "postgresql":
        with session.conn.cursor() as cur:
            cur.execute("SET statement_timeout = 30000")
            cur.execute(sql, prepare=True)  # une seule instruction
            return app.read_result(cur, 200)
    single = session.open(multi=False)
    try:
        with single.cursor() as cur:
            cur.execute(sql)
            return app.read_result(cur, 200)
    finally:
        single.close()


def call(name, args, allowed):
    profiles = {p["name"]: p for p in app.load_saved() if p.get("name") in allowed and p.get("kind") in ENGINES}
    if name == "list_connections":
        return [{"name": p["name"], "kind": p["kind"]} for p in profiles.values()]
    if args.get("connection") not in profiles:
        raise ValueError("Connexion inconnue ou non autorisée.")
    session = app.Session({**profiles[args["connection"]], "readonly": True, "create": False,
                           "password": os.environ.get("SQLAI_PASSWORD") or os.environ.get("SQL_ATELIER_PASSWORD", "")})
    try:
        if name == "list_tables":
            return [{"schema": t["schema"], "name": t["name"], "type": t["type"]} for t in session.schema()]
        if name == "describe_table":
            return [t for t in session.schema() if t["name"] == args["table"]]
        if name == "run_query":
            return read_query(session, args["sql"])
        if name == "explain_query":
            if not READ.match(args["sql"]):
                raise ValueError("Seules les requêtes de lecture sont acceptées.")
            return advanced.plan(session, {"sql": args["sql"]})
        raise ValueError("Outil inconnu.")
    finally:
        session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--allow", action="append", required=True)
    allowed = set(parser.parse_args().allow)
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if "id" not in message:
            continue
        method, params = message.get("method"), message.get("params") or {}
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        if method == "initialize":
            reply["result"] = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                               "capabilities": {"tools": {}}, "serverInfo": {"name": "sqlai", "version": "3.0"}}
        elif method == "ping":
            reply["result"] = {}
        elif method == "tools/list":
            reply["result"] = {"tools": TOOLS}
        elif method == "tools/call":
            try:
                value, failed = call(params.get("name"), params.get("arguments") or {}, allowed), False
            except Exception as error:
                value, failed = str(error), True
            reply["result"] = {"isError": failed, "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False, default=str)}]}
        else:
            reply["error"] = {"code": -32601, "message": "Méthode inconnue"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
