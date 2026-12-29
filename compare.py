"""Comparaison de deux bases : détails de structure (index, liens, colonnes, CHECK, vues) et données.

Rien n'est modifié ici : les scripts sont seulement proposés, à relire puis exécuter par l'utilisateur.
"""
import datetime
import json
import math
import re
import uuid
from decimal import Decimal, InvalidOperation

import app
import extras

MAX_ROWS = 100_000    # par table et par base : au-delà, la table n'est pas comparée (jamais à moitié)
MAX_SHOWN = 5_000     # lignes renvoyées à l'écran et aux exports, par catégorie ; le script les contient toutes
NOT_USER = "('pg_catalog','information_schema')"


def rows_of(session, sql):
    return session.run(sql, 0, 120)["results"][0]["rows"]


def quoter(session):
    return lambda name: extras.raw(session, name, False)


# --- Structure ---
def structure(session, data):
    """Tout ce que la liste des tables ne dit pas."""
    extras.sql_session(session)
    # MySQL voit toutes les bases du serveur : ne comparer que celle de la connexion.
    database = rows_of(session, "SELECT database()")[0][0] if session.kind == "mysql" else None
    indexes, foreign_keys = read_links(session)
    return {"indexes": indexes, "foreign_keys": foreign_keys, "columns": read_columns(session),
            "checks": read_checks(session), "views": read_views(session, database), "database": database}


def read_links(session):
    query = lambda sql: rows_of(session, sql)
    q = quoter(session)
    listed = lambda names: ", ".join(q(n) for n in names)
    indexes, keys = {}, {}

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
                f"""SELECT n.nspname, t.relname, c.relname, i.indisunique, pg_get_indexdef(i.indexrelid),
                          pg_get_indexdef(i.indexrelid, k, true)
                   FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid JOIN pg_class t ON t.oid=i.indrelid
                   JOIN pg_namespace n ON n.oid=t.relnamespace CROSS JOIN LATERAL generate_series(1, i.indnkeyatts) k
                   WHERE NOT i.indisprimary AND i.indisvalid AND n.nspname NOT IN {NOT_USER}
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
    return list(indexes.values()), list(keys.values())


def is_mariadb(session):
    return "mariadb" in session.conn.get_server_info().lower()


def read_columns(session):
    """NOT NULL, valeur par défaut, compteur automatique, colonne calculée, et la définition à réécrire."""
    q = quoter(session)
    found = []

    def add(schema, table, name, ctype, notnull, default, auto=False, extra="", generated=False):
        found.append({"schema": schema, "table": table, "name": name, "type": ctype, "notnull": bool(notnull),
                      "default": default, "auto": auto, "extra": extra, "generated": generated})

    if session.kind == "sqlite":
        for table, name, ctype, notnull, default, hidden in rows_of(session, """
                SELECT m.name, x.name, x.type, x."notnull", x.dflt_value, x.hidden
                FROM sqlite_master m JOIN pragma_table_xinfo(m.name) x
                WHERE m.type='table' AND m.name NOT LIKE 'sqlite_%' ORDER BY m.name, x.cid"""):
            if default is not None and not re.fullmatch(
                    r"(?is)'(?:[^']|'')*'|[+-]?[\d.]+(e[+-]?\d+)?|x'[0-9a-f]*'|null|true|false|current_\w+", default):
                default = f"({default})"  # une expression s'écrit entre parenthèses
            add("main", table, name, ctype, notnull, default, generated=hidden in (2, 3))
    elif session.kind == "postgresql":
        for schema, table, name, ctype, notnull, default, identity, generated in rows_of(session, f"""
                SELECT n.nspname, c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
                       pg_get_expr(d.adbin, d.adrelid), a.attidentity::text, a.attgenerated::text
                FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
                LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
                WHERE c.relkind IN ('r','p') AND n.nspname NOT IN {NOT_USER}
                  AND n.nspname NOT LIKE 'pg_toast%' ORDER BY 1, 2, a.attnum"""):
            auto = bool(identity) or (default or "").startswith("nextval(")
            add(schema, table, name, ctype, notnull, None if auto or generated else default, auto,
                {"a": "ALWAYS", "d": "BY DEFAULT"}.get(identity, "") if identity else (default if generated else ""),
                bool(generated))
    else:
        maria = is_mariadb(session)
        generation = "generation_expression"
        for schema, table, name, ctype, nullable, default, extra, expression in rows_of(session, f"""
                SELECT table_schema, table_name, column_name, column_type, is_nullable, column_default, extra,
                       {generation} FROM information_schema.columns
                WHERE table_schema=database() ORDER BY table_name, ordinal_position"""):
            extra = (extra or "").lower()
            generated = bool(re.search(r"\b(virtual|stored|persistent)\b", extra))
            if maria:  # MariaDB donne déjà une expression, et « NULL » pour « pas de valeur »
                default = None if default == "NULL" else default
            elif default is not None and "default_generated" in extra:
                default = default if re.match(r"(?i)current_timestamp", default) else f"({default})"
            elif default is not None and not re.match(r"(?i)b'", default):
                default = "'" + default.replace("\\", "\\\\").replace("'", "''") + "'"
            update = re.search(r"on update \S+", extra)
            storage = "STORED" if re.search(r"stored|persistent", extra) else "VIRTUAL"
            add(schema, table, name, ctype, nullable == "NO", None if generated else default,
                "auto_increment" in extra,
                f"GENERATED ALWAYS AS ({expression}) {storage}" if generated else (update[0].upper() if update else ""),
                generated)

    for column in found:
        column["ddl"] = column_definition(session.kind, column)
        if session.kind == "sqlite":
            continue
        table = (q(column["schema"]) + "." if session.kind == "postgresql" else "") + q(column["table"])
        column["alter"] = alter_column(session.kind, table, q(column["name"]), column)
    return found


def column_definition(kind, c):
    ctype, default, notnull = c["type"] or "", c["default"], " NOT NULL" if c["notnull"] else ""
    if kind == "postgresql":
        if c["generated"]:
            return f"{ctype} GENERATED ALWAYS AS ({c['extra']}) STORED{notnull}"
        if c["auto"]:
            if c["extra"]:
                return f"{ctype} GENERATED {c['extra']} AS IDENTITY{notnull}"
            serial = {"smallint": "smallserial", "integer": "serial", "bigint": "bigserial"}.get(ctype, ctype)
            return f"{serial}{notnull}"
    if kind == "mysql":
        if c["generated"]:
            return f"{ctype} {c['extra']}"
        parts = [ctype, "NOT NULL" if c["notnull"] else "NULL"]
        if default is not None:
            parts.append(f"DEFAULT {default}")
        if c["auto"]:
            parts.append("AUTO_INCREMENT")
        if c["extra"]:
            parts.append(c["extra"])
        return " ".join(parts)
    return f"{ctype}{f' DEFAULT {default}' if default is not None else ''}{notnull}".strip()


def alter_column(kind, table, name, c):
    """Instructions qui donnent à une colonne existante le NOT NULL et la valeur par défaut de la référence."""
    if kind == "mysql":  # MODIFY redéfinit toute la colonne (commentaire et interclassement compris)
        return {"modify": f"ALTER TABLE {table} MODIFY COLUMN {name} {c['ddl']};"}
    head = f"ALTER TABLE {table} ALTER COLUMN {name}"
    return {"notnull": f"{head} {'SET' if c['notnull'] else 'DROP'} NOT NULL;",
            "default": f"{head} SET DEFAULT {c['default']};" if c["default"] is not None else f"{head} DROP DEFAULT;"}


def tidy(sql):
    """Forme de comparaison : les espaces ne comptent pas, sauf dans les textes entre apostrophes."""
    pieces = re.split(r"('(?:[^']|'')*')", sql or "")
    for i in range(0, len(pieces), 2):
        pieces[i] = re.sub(r"\s*([^\w\s])\s*", r"\1", " ".join(f"|{pieces[i]}|".split())[1:-1])
    return "".join(pieces).strip().rstrip(";")


def sqlite_checks(sql):
    """Les CHECK d'une table SQLite ne sont lisibles que dans son texte de création."""
    skip = r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]|--[^\n]*|/\*.*?\*/"""
    tokens = list(re.finditer(skip + r"|(?P<open>\()|(?P<close>\))|(?P<word>\w+)|\s+|.", sql, re.S))
    found, i = [], 0
    while i < len(tokens):
        if (tokens[i]["word"] or "").upper() == "CHECK":
            name = ""
            before = [t for t in tokens[:i] if not t[0].isspace() and not t[0].startswith(("--", "/*"))]
            if len(before) > 1 and before[-2][0].upper() == "CONSTRAINT":
                name = before[-1][0].strip('"`[]')
            j, depth, start = i + 1, 0, None
            while j < len(tokens):
                if tokens[j]["open"]:
                    depth += 1
                    start = tokens[j].start() if start is None else start
                elif tokens[j]["close"]:
                    depth -= 1
                    if depth == 0:
                        found.append((name, "CHECK " + sql[start:tokens[j].end()]))
                        break
                j += 1
            i = j
        i += 1
    return found


def read_checks(session):
    q = quoter(session)
    found = []
    if session.kind == "sqlite":
        for table, sql in rows_of(session, "SELECT name, sql FROM sqlite_master WHERE type='table' "
                                           "AND name NOT LIKE 'sqlite_%' ORDER BY name"):
            note = f"-- SQLite : ajouter ou retirer un CHECK demande de reconstruire la table {table}."
            for name, clause in sqlite_checks(sql or ""):
                found.append({"schema": "main", "table": table, "name": name, "clause": clause,
                              "inline": (f"CONSTRAINT {q(name)} " if name else "") + clause,
                              "create": f"{note}\n-- {' '.join(clause.split())}", "drop": note})
    else:
        if session.kind == "postgresql":
            sql = f"""SELECT n.nspname, c.relname, k.conname, pg_get_constraintdef(k.oid) FROM pg_constraint k
                      JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace
                      WHERE k.contype='c' AND n.nspname NOT IN {NOT_USER} ORDER BY 1, 2, 3"""
        elif is_mariadb(session):
            sql = """SELECT constraint_schema, table_name, constraint_name, check_clause
                     FROM information_schema.check_constraints WHERE constraint_schema=database() ORDER BY 2, 3"""
        else:
            sql = """SELECT t.table_schema, t.table_name, t.constraint_name, c.check_clause
                     FROM information_schema.table_constraints t JOIN information_schema.check_constraints c
                       ON c.constraint_schema=t.constraint_schema AND c.constraint_name=t.constraint_name
                     WHERE t.constraint_type='CHECK' AND t.table_schema=database() ORDER BY 2, 3"""
        maria = session.kind == "mysql" and is_mariadb(session)
        for schema, table, name, clause in rows_of(session, sql):
            if session.kind == "mysql":
                clause = f"CHECK ({clause if maria else clause.replace(chr(92) + chr(39), chr(39))})"
            full = (q(schema) + "." if session.kind == "postgresql" else "") + q(table)
            verb = "CHECK" if session.kind == "mysql" and not maria else "CONSTRAINT"
            found.append({"schema": schema, "table": table, "name": name, "clause": clause,
                          "create": f"ALTER TABLE {full} ADD CONSTRAINT {q(name)} {clause};",
                          "drop": f"ALTER TABLE {full} DROP {verb} {q(name)};"})
    for item in found:
        item["signature"] = tidy(item["clause"])
    return found


def read_views(session, database):
    q = quoter(session)
    found = []

    def add(schema, name, body, create=None, word="VIEW"):
        full = (q(schema) + "." if session.kind == "postgresql" else "") + q(name)
        body = body.strip().rstrip(";")
        found.append({"schema": schema, "name": name, "signature": tidy(body), "body": body,
                      "create": create or f"CREATE {word} {full} AS\n{body};", "drop": f"DROP {word} {full};"})

    if session.kind == "sqlite":
        for name, sql in rows_of(session, "SELECT name, sql FROM sqlite_master WHERE type='view' ORDER BY name"):
            text = sql.strip().rstrip(";")
            # On compare ce qui suit le nom : « CREATE VIEW "v" » et « create view v » sont la même vue.
            head = re.match(r'(?is)create\s+(?:temp\w*\s+)?view\s+(?:if\s+not\s+exists\s+)?'
                            r'(?:"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]|[^\s(]+)', text)
            add("main", name, text[head.end():] if head else text, create=text + ";")
    elif session.kind == "postgresql":
        for schema, name, body, word in rows_of(session, f"""
                SELECT schemaname, viewname, definition, 'VIEW' FROM pg_views WHERE schemaname NOT IN {NOT_USER}
                UNION ALL SELECT schemaname, matviewname, definition, 'MATERIALIZED VIEW' FROM pg_matviews
                ORDER BY 1, 2"""):
            add(schema, name, body, word=word)
    else:
        for schema, name, body in rows_of(session, "SELECT table_schema, table_name, view_definition "
                                                   "FROM information_schema.views WHERE table_schema=database()"):
            add(schema, name, body.replace(q(database) + ".", ""))
    # Une vue qui en lit une autre doit être créée après elle.
    ordered, placed = [], set()

    def place(view, seen=()):
        if view["name"] in placed or view["name"] in seen:
            return
        for other in found:
            if other is not view and re.search(rf"(?<!\w){re.escape(other['name'])}(?!\w)", view["body"]):
                place(other, (*seen, view["name"]))
        placed.add(view["name"])
        ordered.append(view)

    for view in found:
        place(view)
    for view in ordered:
        del view["body"]
    return ordered


# --- Données ---
# Types PostgreSQL que le pilote lit sans perte. Les autres sont lus en texte, tel que le serveur les réécrit.
PG_PLAIN = re.compile(r"(smallint|integer|bigint|numeric|real|double precision|boolean|text|character|bytea|uuid)"
                      r"(\([\d,]+\)| varying(\(\d+\))?)?$")


def read_table(session, table, columns, both_postgres):
    q = quoter(session)
    types = {c["name"]: c["type"] or "" for c in table["columns"]}
    selected = ", ".join(q(c) + ("::text" if both_postgres and not PG_PLAIN.match(types[c]) else "") for c in columns)
    prefix = "" if session.kind == "sqlite" else q(table["schema"]) + "."
    reader = session.open(multi=False)
    try:
        cur = reader.cursor()
        if session.kind == "postgresql":
            cur.execute("SET TIME ZONE 'UTC'")  # la même heure s'écrit pareil des deux côtés
        cur.execute(f"SELECT {selected} FROM {prefix}{q(table['name'])}")
        rows = cur.fetchmany(MAX_ROWS + 1)
        cur.close()
    finally:
        reader.close()
    return [tuple(bytes(v) if isinstance(v, memoryview) else v for v in row) for row in rows]


def utc_naive(value):
    if isinstance(value, datetime.datetime) and value.tzinfo:
        return value.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return value


def clock(value):
    """Un TIME de MySQL arrive comme une durée."""
    micro = value // datetime.timedelta(microseconds=1)
    sign, micro = "-" if micro < 0 else "", abs(micro)
    seconds, micro = divmod(micro, 1_000_000)
    text = f"{sign}{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"
    return text + (f".{micro:06}" if micro else "")


def normal(value, is_json=False, strict=False):
    """Forme commune d'une valeur, pour comparer deux pilotes qui ne la rendent pas pareil."""
    if value is None:
        return None
    if is_json:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                pass
        return "j" + json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    if isinstance(value, (bool, int, float, Decimal)):
        try:
            number = Decimal(int(value)) if isinstance(value, bool) else Decimal(str(value))
            text = format(number, "f")
        except (InvalidOperation, ValueError):
            text = str(value)
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        # Entre deux moteurs, le texte « 5 » et le nombre 5 désignent la même valeur ; sinon non.
        return ("n" if strict else "") + ("0" if text == "-0" else text)
    if isinstance(value, datetime.datetime):
        return utc_naive(value).isoformat(sep=" ")
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, datetime.timedelta):
        return clock(value)
    if isinstance(value, bytes):
        return "x" + value.hex()
    if isinstance(value, (dict, list, set, tuple)):
        return json.dumps(sorted(value) if isinstance(value, set) else value, sort_keys=True,
                          ensure_ascii=False, default=str)
    return str(value)


def literal(kind, value, ctype=""):
    """Écrit une valeur dans le dialecte de la base à mettre à jour."""
    def text(s):
        if kind == "mysql":
            s = s.replace("\\", "\\\\")
        return "'" + s.replace("'", "''") + "'"

    if value is None:
        return "NULL"
    if kind == "postgresql" and ctype == "boolean" and value in (0, 1):
        value = bool(value)
    if isinstance(value, bool):
        return ("TRUE" if value else "FALSE") if kind == "postgresql" else str(int(value))
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (float, Decimal)):
        finite = math.isfinite(value) if isinstance(value, float) else value.is_finite()
        return (repr(value) if isinstance(value, float) else str(value)) if finite else text(str(value))
    if isinstance(value, bytes):
        return f"'\\x{value.hex()}'::bytea" if kind == "postgresql" else f"X'{value.hex()}'"
    if isinstance(value, datetime.datetime):
        return text((utc_naive(value) if kind != "postgresql" else value).isoformat(sep=" "))
    if isinstance(value, (datetime.date, datetime.time)):
        return text(value.isoformat())
    if isinstance(value, datetime.timedelta):
        return text(clock(value))
    if isinstance(value, uuid.UUID):
        return text(str(value))
    if isinstance(value, (dict, list, set, tuple)):
        if kind == "postgresql" and ctype.endswith("[]") and isinstance(value, (list, tuple)):
            return f"ARRAY[{', '.join(literal(kind, v) for v in value)}]::{ctype}"
        return text(json.dumps(sorted(value) if isinstance(value, set) else value, ensure_ascii=False, default=str))
    return text(str(value))


def commented(statement):
    """Chaque ligne commentée, même quand une valeur contient des retours à la ligne."""
    return "\n".join("-- " + line for line in re.split(r"\r\n|\r|\n", statement))


def find(session, schema, name, same_schema=False):
    """La table du même nom : dans le même schéma, sinon (autre moteur) dans le schéma courant."""
    tables = [t for t in session.schema() if t["type"] == "table" and t["name"] == name]
    same = [t for t in tables if t["schema"] == schema]
    if session.kind != "mysql" and (same or (same_schema and schema)):
        return same[0] if same else None
    default = extras.default_schema_of(session)
    found = next((t for t in tables if t["schema"] == default), None)
    # Entre moteurs, une table rangée dans un autre schéma compte aussi, s'il n'y a aucun doute.
    if not found and session.kind == "postgresql" and len(tables) == 1:
        found = tables[0]
    return found


def data_table(source, data):
    """Compare les lignes d'une table : A (la connexion) est la référence, B la base à mettre à jour."""
    destination = app.SESSIONS.get(data.get("target"))
    if destination is None:
        raise ValueError("La seconde connexion est fermée.")
    extras.sql_session(source)
    extras.sql_session(destination)
    name = data.get("table")
    both = source.kind == destination.kind == "postgresql"
    left = find(source, data.get("schema"), name, both)
    right = find(destination, data.get("schema"), name, both)
    if not left or not right:
        return {"skipped": f"Table absente de {'A' if not left else 'B'} : comparez d'abord les structures."}

    ignored = [re.compile(re.escape(p.strip()).replace(r"\*", ".*"), re.I)
               for p in data.get("ignore") or [] if p.strip()]
    skip = lambda column: any(p.fullmatch(column) for p in ignored)
    described = {session: [c for c in read_columns(session)
                           if c["table"] == name and c["schema"] == table["schema"]]
                 for session, table in ((source, left), (destination, right))}
    computed = {c["name"] for columns in described.values() for c in columns if c["generated"]}
    theirs = {c["name"]: c for c in right["columns"]}
    mine = {c["name"] for c in left["columns"]}
    key = [c["name"] for c in left["columns"] if c["pk"]] or [c["name"] for c in right["columns"] if c["pk"]]
    if not all(k in mine and k in theirs for k in key):
        key = []
    columns = [c["name"] for c in left["columns"]
               if c["name"] in theirs and c["name"] not in computed and (c["name"] in key or not skip(c["name"]))]
    if not columns:
        return {"skipped": "Aucune colonne commune à comparer."}
    notes = []
    if source.kind != destination.kind and right["schema"] not in (left["schema"], "public", "main") \
            and destination.kind == "postgresql":
        notes.append(f"Dans B : {right['schema']}.{name}.")
    only_left = [c for c in mine if c not in theirs and not skip(c)]
    only_right = [c for c in theirs if c not in mine and not skip(c)]
    if only_left or only_right:
        notes.append("Colonnes non comparées : "
                     + ", ".join(sorted(only_left)) + (" (dans A seulement)" if only_left else "")
                     + (" ; " if only_left and only_right else "")
                     + ", ".join(sorted(only_right)) + (" (dans B seulement)" if only_right else ""))

    a, b = read_table(source, left, columns, both), read_table(destination, right, columns, both)
    if len(a) > MAX_ROWS or len(b) > MAX_ROWS:
        return {"skipped": f"Plus de {MAX_ROWS:,} lignes : table non comparée.".replace(",", " ")}

    types = {c["name"]: (c["type"] or "").lower() for c in right["columns"]}
    json_columns = {c["name"] for t in (left, right) for c in t["columns"] if "json" in (c["type"] or "").lower()}
    strict = source.kind == destination.kind
    shape = lambda row: tuple(normal(v, c in json_columns, strict) for c, v in zip(columns, row))
    shapes_a, shapes_b = [shape(r) for r in a], [shape(r) for r in b]
    at = [columns.index(k) for k in key]
    if key:
        keys_a = [tuple(s[i] for i in at) for s in shapes_a]
        keys_b = [tuple(s[i] for i in at) for s in shapes_b]
        if any(len(set(keys)) != len(keys) or any(None in k for k in keys) for keys in (keys_a, keys_b)):
            key = []
            notes.append("Clé primaire vide ou en double : lignes comparées en entier.")
    elif not key:
        notes.append("Pas de clé primaire : lignes comparées en entier, modifications non repérées.")

    added, removed, changed, same = [], [], [], 0
    if key:
        index = {k: i for i, k in enumerate(keys_b)}
        for i, k in enumerate(keys_a):
            j = index.pop(k, None)
            if j is None:
                added.append(a[i])
                continue
            differ = [n for n in range(len(columns)) if shapes_a[i][n] != shapes_b[j][n]]
            if differ:
                changed.append((a[i], b[j], differ))
            else:
                same += 1
        removed = [b[j] for j in index.values()]
    else:
        count = {}
        for j, s in enumerate(shapes_b):
            count.setdefault(s, []).append(j)
        for i, s in enumerate(shapes_a):
            if count.get(s):
                count[s].pop()
                same += 1
            else:
                added.append(a[i])
        removed = [b[j] for left_over in count.values() for j in left_over]

    order = [columns.index(k) for k in key] or range(len(columns))
    rank = lambda row: tuple((0, row[i], "") if isinstance(row[i], (int, float, Decimal)) and row[i] == row[i]
                             else (1, 0, str(row[i])) for i in order)
    added.sort(key=rank)
    removed.sort(key=rank)
    changed.sort(key=lambda item: rank(item[1]))

    kind, q = destination.kind, quoter(destination)
    full = (q(right["schema"]) + "." if kind == "postgresql" else "") + q(right["name"])
    value = lambda n, row: literal(kind, row[n], types[columns[n]])

    def where(row, names):
        parts = []
        for column in names:
            n = columns.index(column)
            if row[n] is None:
                parts.append(f"{q(column)} IS NULL")
            else:
                parts.append(f"{q(column)} = {value(n, row)}")
        return " AND ".join(parts)

    everything = range(len(columns))
    head = f"INSERT INTO {full} ({', '.join(map(q, columns))})"
    if kind == "postgresql":
        head += " OVERRIDING SYSTEM VALUE"  # colonnes « identité »
    inserts = [f"{head} VALUES ({', '.join(value(n, row) for n in everything)});" for row in added]
    updates = [f"UPDATE {full} SET {', '.join(f'{q(columns[n])} = {value(n, new)}' for n in differ)} "
               f"WHERE {where(old, key)};" for new, old, differ in changed]
    deletes = [commented(f"DELETE FROM {full} WHERE {where(row, key or columns)};") for row in removed]
    after = []
    if inserts and kind == "postgresql":
        literal_full = literal(kind, full)
        for column in described[destination]:
            if column["auto"] and column["name"] in columns:
                sequence = f"pg_get_serial_sequence({literal_full}, {literal(kind, column['name'])})"
                after.append(f"SELECT setval({sequence}, greatest((SELECT max({q(column['name'])}) FROM {full}), "
                             f"coalesce(pg_sequence_last_value({sequence}), 1)));")

    show = lambda row: [app.cell(v) for v in row]
    return {
        "columns": columns, "key": key, "notes": notes, "same": same,
        "counts": {"a": len(a), "b": len(b), "added": len(added), "removed": len(removed), "changed": len(changed)},
        "added": [show(r) for r in added[:MAX_SHOWN]],
        "removed": [show(r) for r in removed[:MAX_SHOWN]],
        "changed": [{"key": show(old[columns.index(k)] for k in key),
                     "columns": [[columns[n], app.cell(new[n]), app.cell(old[n])] for n in differ]}
                    for new, old, differ in changed[:MAX_SHOWN]],
        "script": {"delete": deletes, "insert": inserts, "update": updates, "after": after},
    }


SESSION = {"structure": structure, "data_table": data_table}
