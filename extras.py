"""Données de l'interface, coffre de mots de passe, copie de table, écritures vérifiées, Ollama."""
import datetime
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.request
import uuid
from decimal import Decimal
from pathlib import Path

import app
import features

# --- Historique, favoris, onglets : sur le disque, car le port (donc le stockage du navigateur) peut changer ---
DATA = Path.home() / ".sqlai-data.json"
KEYS = {"history", "favorites", "tabs", "theme", "descriptions"}
DATA_LOCK = threading.Lock()


def read_data():
    try:
        data = json.loads(DATA.read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def data_load(data):
    return {k: v for k, v in read_data().items() if k in KEYS}


def data_save(data):
    key, value = data.get("key"), data.get("value")
    if key not in KEYS:
        raise ValueError("Donnée inconnue.")
    if len(json.dumps(value)) > 3_000_000:
        raise ValueError("Données trop volumineuses.")
    with DATA_LOCK:
        saved = read_data()
        if not saved and DATA.exists():
            try:
                json.loads(DATA.read_text("utf-8"))
            except ValueError:
                os.replace(DATA, DATA.with_name(DATA.name + ".bak"))
        saved[key] = value
        temporary = DATA.with_name(f"{DATA.name}.{os.getpid()}.tmp")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(saved, handle, ensure_ascii=False)
        os.replace(temporary, DATA)  # jamais de fichier à moitié écrit
    return {}


# --- Mots de passe dans le coffre du système (Windows, macOS, Secret Service) ---
SERVER_FIELDS = ("name", "kind", "host", "port", "user", "database", "sslmode", "ssl_ca",
                 "ssh_host", "ssh_port", "ssh_user", "ssh_key")


def keyring_module():
    try:
        import keyring
    except ImportError:
        raise ValueError("Coffre indisponible : installez le paquet « keyring » (pip install keyring).")
    backend = type(keyring.get_keyring())
    label = f"{backend.__module__}.{backend.__name__}".lower()
    if any(word in label for word in ("fail", "null", "plaintext")):
        raise ValueError("Aucun coffre de mots de passe sûr n'est disponible sur ce système.")
    return keyring


def account(cfg):
    """L'entrée dépend du serveur visé : un profil modifié ou importé ne reçoit pas l'ancien mot de passe."""
    identity = json.dumps([str(cfg.get(field) or "") for field in SERVER_FIELDS])
    return hashlib.sha256(identity.encode()).hexdigest()


def vault_fill(data):
    if data.get("vault") and not data.get("password"):
        stored = keyring_module().get_password("SQLai", account(data))
        if stored:
            return {**data, "password": stored}
    return data


def vault_store(data):
    """Appelée après une connexion réussie : un mot de passe faux n'est jamais mémorisé."""
    if data.get("vault") and data.get("password"):
        keyring_module().set_password("SQLai", account(data), data["password"])
    elif not data.get("vault"):
        for profile in app.load_saved():
            if profile.get("name") == data.get("name") and profile.get("vault"):
                vault_forget(profile)


def vault_forget(data):
    try:
        keyring_module().delete_password("SQLai", account(data))
    except Exception:  # rien à effacer, ou pas de coffre
        pass


# --- Copie d'une table d'une connexion à une autre ---
MAX_COPY = 200_000
SQL_KINDS = ("sqlite", "postgresql", "mysql")


def sql_session(session):
    if session.kind not in SQL_KINDS or getattr(session, "redshift", False):
        raise ValueError("Disponible pour SQLite, PostgreSQL et MySQL/MariaDB.")


def map_type(source_type, source, target, key):
    """Type de colonne pour la base d'arrivée. Entre moteurs différents, c'est une approximation."""
    text = (source_type or "").lower()
    if source == target and source != "sqlite":
        return source_type
    size = re.search(r"\((\d+)(?:\s*,\s*(\d+))?\)", text)
    pick = {"postgresql": 0, "mysql": 1, "sqlite": 2}[target]
    if text.endswith("[]"):
        return ("TEXT", "LONGTEXT", "TEXT")[pick]
    if "bool" in text or text == "tinyint(1)":
        return "BOOLEAN"
    if "interval" in text:
        return ("INTERVAL", "VARCHAR(64)", "TEXT")[pick]
    if "int" in text or "serial" in text:
        return "BIGINT" if target != "sqlite" else "INTEGER"
    if "numeric" in text or "decimal" in text:
        if size:
            return f"NUMERIC({size[1]},{size[2] or 0})"
        return ("NUMERIC", "DECIMAL(38,10)", "NUMERIC")[pick]
    if any(w in text for w in ("real", "double", "float")):
        return ("DOUBLE PRECISION", "DOUBLE", "REAL")[pick]
    if any(w in text for w in ("blob", "bytea", "binary")):
        return ("BYTEA", "LONGBLOB", "BLOB")[pick]
    if "timestamp" in text or "datetime" in text:
        zoned = "with time zone" in text and target == "postgresql"
        return ("TIMESTAMPTZ" if zoned else "TIMESTAMP", "DATETIME(6)", "TEXT")[pick]
    if text.startswith("date"):
        return ("DATE", "DATE", "TEXT")[pick]
    if text.startswith("time"):
        return ("TIME", "TIME(6)", "TEXT")[pick]
    if "json" in text:
        return ("JSONB", "JSON", "TEXT")[pick]
    if "uuid" in text:
        return ("UUID", "CHAR(36)", "TEXT")[pick]
    if target == "mysql":  # une clé primaire ne peut pas être un TEXT
        return f"VARCHAR({min(int(size[1]), 768) if size else 255})" if key or "char" in text and size else "LONGTEXT"
    return "TEXT"


def adapt(value, target, array):
    if isinstance(value, memoryview):
        return bytes(value)
    if isinstance(value, dict) or (isinstance(value, (list, set, tuple)) and not (target == "postgresql" and array)):
        return json.dumps(sorted(value) if isinstance(value, set) else value, ensure_ascii=False, default=str)
    if isinstance(value, (uuid.UUID, datetime.timedelta)):
        return str(value)
    if target == "sqlite":
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, (datetime.date, datetime.time)):
            return value.isoformat(sep=" ") if isinstance(value, datetime.datetime) else value.isoformat()
    return value


def raw(session, name, params=True):
    return features.quote(session, name, params)


def copy_table(source, data):
    destination = app.SESSIONS.get(data.get("target"))
    if destination is None:
        raise ValueError("Connexion d'arrivée fermée.")
    sql_session(source)
    sql_session(destination)
    if destination.readonly:
        raise ValueError("La connexion d'arrivée est en lecture seule.")
    table = next((t for t in source.schema()
                  if t["schema"] == data.get("schema") and t["name"] == data.get("table")), None)
    if not table:
        raise ValueError("Table source introuvable.")
    name = (data.get("name") or table["name"]).strip()
    existing = destination.schema()
    default_schema = default_schema_of(destination)
    found = next((t for t in existing if t["name"] == name and t["schema"] == default_schema), None)
    if found and source is destination and found["schema"] == table["schema"] and name == table["name"]:
        raise ValueError("La source et l'arrivée sont la même table.")
    if data.get("create") and found:
        raise ValueError(f"La table {name} existe déjà à l'arrivée.")
    if not data.get("create") and (not found or found["type"] != "table"):
        raise ValueError(f"La table {name} n'existe pas à l'arrivée : cochez « Créer la table ».")
    with destination.lock:
        destination.ensure_open()
        if features.in_transaction(destination):
            raise ValueError("Une transaction est ouverte sur la connexion d'arrivée : faites Commit ou Rollback d'abord.")
    columns = [c["name"] for c in table["columns"]]
    if found:
        missing = [c for c in columns if c not in {x["name"] for x in found["columns"]}]
        if missing:
            raise ValueError("Colonnes absentes à l'arrivée : " + ", ".join(missing))

    reader = source.open()
    try:
        cur = reader.cursor()
        prefix = "" if source.kind == "sqlite" else raw(source, table["schema"], False) + "."
        cur.execute(f"SELECT {', '.join(raw(source, c, False) for c in columns)} "
                    f"FROM {prefix}{raw(source, table['name'], False)}")
        rows = cur.fetchmany(MAX_COPY + 1)
        cur.close()
    finally:
        reader.close()
    if len(rows) > MAX_COPY:
        raise ValueError(f"Plus de {MAX_COPY:,} lignes : utilisez une sauvegarde ou les outils du serveur.".replace(",", " "))
    arrays = [c["type"].endswith("[]") for c in table["columns"]]
    values = [[adapt(v, destination.kind, arrays[i]) for i, v in enumerate(row)] for row in rows]

    plain = lambda n: raw(destination, n, False)
    full = ("" if destination.kind == "sqlite" else plain(default_schema) + ".") + plain(name)
    created = False
    if data.get("create"):
        keys = [c["name"] for c in table["columns"] if c["pk"]]
        parts = [f"{plain(c['name'])} {map_type(c['type'], source.kind, destination.kind, c['pk'])}"
                 for c in table["columns"]]
        if keys:
            parts.append(f"PRIMARY KEY ({', '.join(plain(k) for k in keys)})")
        destination.run(f"CREATE TABLE {full} ({', '.join(parts)})", 0, 30)
        created = True
    try:
        if destination.kind == "postgresql":  # PostgreSQL n'accepte pas 0/1 dans un booléen (MySQL en fournit)
            target_table = next(t for t in destination.schema() if t["name"] == name and t["schema"] == default_schema)
            booleans = {c["name"] for c in target_table["columns"] if c["type"] == "boolean"}
            values = [[bool(v) if columns[i] in booleans and v in (0, 1) else v for i, v in enumerate(row)]
                      for row in values]
        hold = "?" if destination.kind == "sqlite" else "%s"
        prefix = "" if destination.kind == "sqlite" else raw(destination, default_schema) + "."
        sql = (f"INSERT INTO {prefix}{raw(destination, name)} ({', '.join(raw(destination, c) for c in columns)}) "
               + ("OVERRIDING SYSTEM VALUE " if destination.kind == "postgresql" else "")  # colonnes « identité »
               + f"VALUES ({', '.join([hold] * len(columns))})")
        with features.atomic(destination) as cur:
            if values:
                cur.executemany(sql, values)
    except BaseException:
        if created:  # ne pas laisser une table vide derrière un échec
            destination.run(f"DROP TABLE {full}", 0, 30)
        raise
    warning = ""
    if destination.kind == "postgresql" and not created:
        try:
            advance_sequences(destination, default_schema, name, columns)
        except Exception as error:  # la copie est faite : signaler seulement
            warning = f"Compteur d'identifiants non avancé : {str(error).splitlines()[0]}"
    return {"count": len(values), "warning": warning}


def advance_sequences(session, schema, table, columns):
    """Les identifiants copiés ne font pas avancer les séquences : le prochain ajout entrerait en collision."""
    literal = lambda text: "'" + text.replace("'", "''") + "'"
    full = raw(session, schema, False) + "." + raw(session, table, False)
    for column in columns:
        found = session.run(f"SELECT pg_get_serial_sequence({literal(full)}, {literal(column)})", 0, 30)
        sequence = found["results"][0]["rows"][0][0]
        if sequence:
            top = raw(session, column, False)
            session.run(f"SELECT setval({literal(sequence)}, m) FROM (SELECT max({top}) AS m FROM {full}) x "
                        f"WHERE m > coalesce(pg_sequence_last_value({literal(sequence)}), 0)", 0, 30)


def default_schema_of(session):
    if session.kind == "sqlite":
        return "main"
    sql = "SELECT current_schema()" if session.kind == "postgresql" else "SELECT database()"
    value = session.run(sql, 0, 30)["results"][0]["rows"][0][0]
    if not value:
        raise ValueError("Indiquez une base dans la connexion d'arrivée.")
    return value


# --- Index et clés étrangères, pour la comparaison de structures ---
def structure(session, data):
    sql_session(session)
    query = lambda sql: session.run(sql, 0, 60)["results"][0]["rows"]
    q = lambda name: raw(session, name, False)
    listed = lambda names: ", ".join(q(n) for n in names)
    indexes, keys = {}, {}
    # MySQL voit toutes les bases du serveur : ne comparer que celle de la connexion.
    database = query("SELECT database()")[0][0] if session.kind == "mysql" else None

    def index(schema, table, name, unique):
        return indexes.setdefault((schema, table, name), {
            "schema": schema, "table": table, "name": name, "unique": bool(unique), "columns": [], "parts": []})

    def foreign(schema, table, name, ref_schema, ref_table, on_delete, on_update):
        rule = lambda value: "NO ACTION" if value in (None, "RESTRICT", "a", "r") else {
            "c": "CASCADE", "n": "SET NULL", "d": "SET DEFAULT"}.get(value, value)
        return keys.setdefault((schema, table, name), {
            "schema": schema, "table": table, "name": name, "ref_schema": ref_schema, "ref_table": ref_table,
            "on_delete": rule(on_delete), "on_update": rule(on_update), "columns": [], "ref_columns": []})

    if session.kind == "sqlite":
        for table, name, unique, origin, column, desc, sql in query(
                """SELECT m.name, l.name, l."unique", l.origin, x.name, x."desc", s.sql
                   FROM sqlite_master m JOIN pragma_index_list(m.name) l JOIN pragma_index_xinfo(l.name) x
                   LEFT JOIN sqlite_master s ON s.type='index' AND s.name=l.name
                   WHERE m.type='table' AND m.name NOT LIKE 'sqlite_%' AND l.origin<>'pk' AND x.key=1
                   ORDER BY m.name, l.name, x.seqno"""):
            item = index("main", table, name, unique)
            item["columns"].append(column or "(expression)")
            item["parts"].append((column or "(expression)") + (" DESC" if desc else ""))
            item["sql"] = sql
        for table, number, column, ref_table, ref_column, on_update, on_delete in query(
                """SELECT m.name, f.id, f."from", f."table", f."to", f.on_update, f.on_delete
                   FROM sqlite_master m JOIN pragma_foreign_key_list(m.name) f
                   WHERE m.type='table' ORDER BY m.name, f.id, f.seq"""):
            item = foreign("main", table, number, "main", ref_table, on_delete, on_update)
            item["columns"].append(column)
            if ref_column:
                item["ref_columns"].append(ref_column)
    elif session.kind == "postgresql":
        for schema, table, name, unique, definition, column in query(
                """SELECT n.nspname, t.relname, c.relname, i.indisunique, pg_get_indexdef(i.indexrelid),
                          pg_get_indexdef(i.indexrelid, k, true)
                   FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid JOIN pg_class t ON t.oid=i.indrelid
                   JOIN pg_namespace n ON n.oid=t.relnamespace CROSS JOIN LATERAL generate_series(1, i.indnkeyatts) k
                   WHERE NOT i.indisprimary AND i.indisvalid AND n.nspname NOT IN ('pg_catalog','information_schema')
                     AND n.nspname NOT LIKE 'pg_toast%' ORDER BY 1, 2, 3, k"""):
            item = index(schema, table, name, unique)
            item["columns"].append(column)
            item["sql"] = definition
        for schema, table, name, ref_schema, ref_table, on_delete, on_update, column, ref_column in query(
                """SELECT n.nspname, c.relname, k.conname, fn.nspname, f.relname, k.confdeltype::text,
                          k.confupdtype::text, a.attname, fa.attname
                   FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace
                   JOIN pg_class f ON f.oid=k.confrelid JOIN pg_namespace fn ON fn.oid=f.relnamespace
                   CROSS JOIN LATERAL generate_subscripts(k.conkey, 1) i
                   JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.conkey[i]
                   JOIN pg_attribute fa ON fa.attrelid=f.oid AND fa.attnum=k.confkey[i]
                   WHERE k.contype='f' ORDER BY 1, 2, 3, i"""):
            item = foreign(schema, table, name, ref_schema, ref_table, on_delete, on_update)
            item["columns"].append(column)
            item["ref_columns"].append(ref_column)
    else:
        for schema, table, name, not_unique, column, part, method in query(
                """SELECT table_schema, table_name, index_name, non_unique, column_name, sub_part, index_type
                   FROM information_schema.statistics WHERE index_name<>'PRIMARY'
                     AND table_schema NOT IN ('mysql','information_schema','performance_schema','sys')
                     AND table_schema=coalesce(database(), table_schema)
                   ORDER BY table_schema, table_name, index_name, seq_in_index"""):
            item = index(schema, table, name, not int(not_unique))
            item["columns"].append(column or "(expression)")
            item["parts"].append((column, part))
            item["method"] = method
        for schema, table, name, ref_schema, ref_table, on_delete, on_update, column, ref_column in query(
                """SELECT k.table_schema, k.table_name, k.constraint_name, k.referenced_table_schema,
                          k.referenced_table_name, r.delete_rule, r.update_rule, k.column_name, k.referenced_column_name
                   FROM information_schema.key_column_usage k JOIN information_schema.referential_constraints r
                     ON r.constraint_schema=k.constraint_schema AND r.constraint_name=k.constraint_name
                        AND r.table_name=k.table_name
                   WHERE k.referenced_table_name IS NOT NULL AND k.table_schema=coalesce(database(), k.table_schema)
                   ORDER BY 1, 2, 3, k.ordinal_position"""):
            item = foreign(schema, table, name, ref_schema, ref_table, on_delete, on_update)
            item["columns"].append(column)
            item["ref_columns"].append(ref_column)

    for item in indexes.values():
        unique = "UNIQUE " if item["unique"] else ""
        sql, parts = item.pop("sql", None), item.pop("parts")
        if session.kind == "postgresql":
            item["signature"] = sql.split(" USING ", 1)[-1]  # méthode, colonnes, condition
            item["create"] = sql + ";"
            item["drop"] = f"DROP INDEX {q(item['schema'])}.{q(item['name'])};"
        elif session.kind == "sqlite":
            where = re.search(r"\)\s*(WHERE\s.+)$", sql or "", re.I | re.S)
            item["signature"] = ",".join(parts) + (" " + " ".join(where[1].split()) if where else "")
            name = item["name"]
            if not sql:  # contrainte UNIQUE de la table : l'index automatique ne se recrée pas sous ce nom
                name = "ux_" + "_".join([item["table"], *item["columns"]])
            item["create"] = (sql + ";" if sql else
                              f"CREATE {unique}INDEX {q(name)} ON {q(item['table'])} ({listed(item['columns'])});")
            item["drop"] = f"DROP INDEX {q(item['name'])};"
        else:
            method = item.pop("method")
            item["signature"] = method + ":" + ",".join(f"{c}({p or ''})" for c, p in parts)
            kind = method + " " if method in ("FULLTEXT", "SPATIAL") else unique
            if any(c is None for c, _ in parts):
                item["create"] = f"-- Index sur expression « {item['name']} » : à recréer à la main."
            else:
                columns = ", ".join(q(c) + (f"({p})" if p and method != "SPATIAL" else "") for c, p in parts)
                item["create"] = f"CREATE {kind}INDEX {q(item['name'])} ON {q(item['table'])} ({columns});"
            item["drop"] = f"DROP INDEX {q(item['name'])} ON {q(item['table'])};"

    for item in keys.values():
        if session.kind == "sqlite":
            item["name"] = ""
        target = q(item["ref_table"])
        if session.kind == "postgresql" or (session.kind == "mysql" and item["ref_schema"] != item["schema"]):
            target = q(item["ref_schema"]) + "." + target
        clause = f"FOREIGN KEY ({listed(item['columns'])}) REFERENCES {target}"
        if item["ref_columns"]:
            clause += f" ({listed(item['ref_columns'])})"
        for event in ("delete", "update"):
            if item["on_" + event] != "NO ACTION":
                clause += f" ON {event.upper()} {item['on_' + event]}"
        item["clause"] = clause
        if session.kind == "sqlite":
            note = f"-- SQLite : ajouter ou retirer une clé étrangère demande de reconstruire la table {item['table']}."
            item["create"], item["drop"] = f"{note}\n-- {clause}", note
        else:
            table = (q(item["schema"]) + "." if session.kind == "postgresql" else "") + q(item["table"])
            item["create"] = f"ALTER TABLE {table} ADD CONSTRAINT {q(item['name'])} {clause};"
            verb = "FOREIGN KEY" if session.kind == "mysql" else "CONSTRAINT"
            item["drop"] = f"ALTER TABLE {table} DROP {verb} {q(item['name'])};"
    return {"indexes": list(indexes.values()), "foreign_keys": list(keys.values()), "database": database}


# --- Bases d'exemple, pour découvrir l'application et la comparaison ---
DEMO = """
CREATE TABLE clients(id INTEGER PRIMARY KEY, nom TEXT, ville TEXT, email TEXT);
CREATE TABLE produits(id INTEGER PRIMARY KEY, libelle TEXT, prix NUMERIC);
CREATE TABLE commandes(id INTEGER PRIMARY KEY, client_id INTEGER REFERENCES clients(id), jour TEXT);
CREATE TABLE lignes(id INTEGER PRIMARY KEY, commande_id INTEGER REFERENCES commandes(id) ON DELETE CASCADE,
                    produit_id INTEGER REFERENCES produits(id), quantite INTEGER);
CREATE INDEX ix_clients_ville ON clients(ville);
CREATE UNIQUE INDEX ux_clients_email ON clients(email);
CREATE INDEX ix_commandes_client ON commandes(client_id);
CREATE INDEX ix_lignes_commande ON lignes(commande_id);
INSERT INTO clients VALUES(1,'Alice','Lyon','alice@exemple.fr'),(2,'Bruno','Paris','bruno@exemple.fr'),
  (3,'Chloé','Lille','chloe@exemple.fr'),(4,'David','Lyon','david@exemple.fr');
INSERT INTO produits VALUES(1,'Clavier',49.9),(2,'Écran',189),(3,'Souris',19.5),(4,'Casque',79);
INSERT INTO commandes VALUES(1,1,'2026-11-03'),(2,2,'2026-11-18'),(3,1,'2026-12-02'),(4,3,'2026-12-15');
INSERT INTO lignes VALUES(1,1,1,1),(2,1,3,2),(3,2,2,1),(4,3,4,1),(5,4,2,2),(6,4,3,1);
"""
# La base « test » est volontairement en retard : une colonne, des index et une ligne manquent.
DEMO_TEST = """
DROP INDEX ix_clients_ville;
DROP INDEX ix_lignes_commande;
DROP INDEX ux_clients_email;
ALTER TABLE clients DROP COLUMN email;
DELETE FROM lignes WHERE id = 6;
"""


def demo(data):
    folder = Path.home() / "sqlai-demo"
    folder.mkdir(exist_ok=True)
    paths = {}
    for name, script in (("demo", DEMO), ("demo-test", DEMO + DEMO_TEST)):
        path = folder / f"{name}.db"
        if not path.exists():  # ne jamais écraser ce que l'utilisateur a modifié
            temporary = folder / f"{name}.tmp"
            temporary.unlink(missing_ok=True)
            db = sqlite3.connect(temporary)
            try:
                db.executescript(script)
                db.commit()
            finally:
                db.close()
            os.replace(temporary, path)
        paths[name] = str(path)
    return paths


# --- Écritures vérifiées : exécuter, montrer le nombre de lignes, puis valider ou annuler ---
PENDING = {}
PENDING_LOCK = threading.Lock()
HOLD = 120  # secondes avant annulation automatique
DML = re.compile(r"\s*(?:(?:--[^\n]*\n|/\*.*?\*/)\s*)*(insert|update|delete|replace)\b", re.I | re.S)


def execute(conn, sql):
    cur = conn.cursor()
    try:
        cur.execute(sql)
    finally:
        cur.close()


def finish(ticket, commit):
    with PENDING_LOCK:
        entry = PENDING.pop(ticket, None)
    if not entry:
        return False
    session, timer = entry
    timer.cancel()
    try:
        execute(session.conn, "COMMIT" if commit else "ROLLBACK")
    except BaseException:
        try:
            execute(session.conn, "ROLLBACK")
        except Exception:  # connexion perdue : le serveur annule lui-même
            pass
        raise
    finally:
        session.lock.release()
    return True


def abandon(session):
    """Avant une déconnexion : annuler ce qui attend une réponse."""
    with PENDING_LOCK:
        tickets = [t for t, (s, _) in PENDING.items() if s is session]
    for ticket in tickets:
        finish(ticket, False)


def safe_begin(session, data):
    sql_session(session)
    if session.readonly:
        raise ValueError("Connexion en lecture seule.")
    statements = data.get("statements")
    if not statements or not all(isinstance(s, str) and DML.match(s) for s in statements):
        raise ValueError("Seuls INSERT, UPDATE, DELETE et REPLACE peuvent être vérifiés.")
    # MySQL accepte plusieurs instructions par appel : au moindre « ; » interne, on renonce à l'essai.
    if session.kind == "mysql" and any(";" in s.rstrip().rstrip(";") for s in statements):
        return {"skipped": "Instruction contenant « ; »."}
    # Le verrou est gardé jusqu'à la réponse : rien d'autre ne doit entrer dans cette transaction.
    if not session.lock.acquire(blocking=False):
        raise ValueError("Une requête est déjà en cours sur cette connexion.")
    kept = begun = False
    try:
        session.ensure_open()
        if features.in_transaction(session):
            return {"skipped": "Une transaction est déjà ouverte."}
        cur = session.conn.cursor()
        try:
            cur.execute("BEGIN IMMEDIATE" if session.kind == "sqlite" else "BEGIN")
            begun = True
            if session.kind == "postgresql":
                cur.execute("SET LOCAL lock_timeout = 10000")
                cur.execute("SET LOCAL statement_timeout = 60000")
            counts = []
            for statement in statements:
                if session.kind == "postgresql":
                    cur.execute(statement, prepare=True)  # refuse « ...; COMMIT »
                else:
                    cur.execute(statement)
                counts.append(cur.rowcount)
        finally:
            cur.close()
        ticket = secrets.token_hex(16)
        timer = threading.Timer(HOLD, finish, (ticket, False))
        timer.daemon = True
        with PENDING_LOCK:
            PENDING[ticket] = (session, timer)
        timer.start()
        kept = True
        return {"ticket": ticket, "counts": counts, "seconds": HOLD}
    finally:
        if not kept:
            try:
                if begun:
                    execute(session.conn, "ROLLBACK")
            finally:
                session.lock.release()


def safe_end(session, data):
    if not finish(data.get("ticket"), data.get("commit") is True):
        raise ValueError("Délai dépassé : les modifications ont été annulées.")
    return {}


# --- Ollama sur cette machine ---
OLLAMA = "http://localhost:11434"


def ollama(data):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(OLLAMA + "/api/tags", timeout=4) as response:
            models = [m["name"] for m in json.load(response).get("models", [])]
    except (OSError, ValueError, KeyError):
        raise ValueError("Ollama ne répond pas. Installez-le depuis ollama.com, lancez-le, "
                         "puis téléchargez un modèle : ollama pull qwen2.5-coder")
    if not models:
        raise ValueError("Ollama fonctionne mais n'a aucun modèle : ollama pull qwen2.5-coder")
    return {"models": models}


GLOBAL = {"data_load": data_load, "data_save": data_save, "ai_ollama": ollama, "demo": demo}
SESSION = {"copy_table": copy_table, "safe_begin": safe_begin, "safe_end": safe_end,
           "structure": structure}
