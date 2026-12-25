"""Lot 3 : Redshift, Redis, MongoDB et tableau de bord de performance."""
import json
import shlex
import threading
import time

import app

REDIS_READ = set("GET MGET STRLEN EXISTS TYPE TTL PTTL SCAN HSCAN SSCAN ZSCAN HGET HGETALL HKEYS HVALS HLEN HMGET "
                 "LRANGE LLEN LINDEX SMEMBERS SCARD SISMEMBER ZRANGE ZCARD ZSCORE ZRANK XRANGE XLEN INFO DBSIZE PING".split())
REDIS_BLOCKING = set("MONITOR SUBSCRIBE PSUBSCRIBE SSUBSCRIBE BLPOP BRPOP BZPOPMIN BZPOPMAX WAIT SHUTDOWN".split())


def text(value):
    if isinstance(value, bytes):
        try:
            return value.decode()
        except UnicodeDecodeError:
            return "0x" + value.hex()
    if isinstance(value, dict):
        return {str(text(k)): text(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [text(v) for v in value]
    return value


def table(columns, rows, limit=0):
    cut = bool(limit) and len(rows) > limit
    return {"columns": columns, "rows": [[app.cell(v) for v in r] for r in rows[:limit or None]], "truncated": cut}


class Other:
    tunnel = None

    def __init__(self, cfg):
        if cfg.get("ssh_host"):
            raise ValueError("Le tunnel SSH n'est pas pris en charge pour ce moteur.")
        self.cfg, self.kind = cfg, cfg["kind"]
        self.readonly = bool(cfg.get("readonly"))
        self.lock = threading.Lock()

    def run(self, source, limit=500, timeout=30):
        with self.lock:
            start = time.perf_counter()
            results = self.execute(source, limit, timeout)
            return {"results": results, "ms": round((time.perf_counter() - start) * 1000, 1)}

    def cancel(self):
        pass


class RedisSession(Other):
    def __init__(self, cfg):
        super().__init__(cfg)
        try:
            import redis
        except ImportError:
            raise ValueError("Pilote manquant : pip install redis")
        self.conn = redis.Redis(host=cfg.get("host") or "localhost", port=int(cfg.get("port") or 6379),
                                db=int(cfg.get("database") or 0), username=cfg.get("user") or None,
                                password=cfg.get("password") or None, ssl=cfg.get("sslmode") == "require",
                                socket_connect_timeout=10, socket_timeout=30)
        self.conn.ping()

    def execute(self, source, limit, timeout):
        commands = [shlex.split(line) for line in source.splitlines()
                    if line.strip() and not line.lstrip().startswith("#")]
        for parts in commands:  # tout vérifier avant d'exécuter quoi que ce soit
            name = parts[0].upper()
            if name in REDIS_BLOCKING:
                raise ValueError(f"{name} bloquerait l'application : non pris en charge.")
            if self.readonly and name not in REDIS_READ:
                raise ValueError(f"Lecture seule : {name} refusé.")
        results = []
        for parts in commands:
            value = text(self.conn.execute_command(*parts))
            if isinstance(value, dict):
                results.append(table(["champ", "valeur"], list(value.items()), limit))
            elif isinstance(value, list) and value and all(isinstance(v, list) and len(v) == 2 for v in value):
                results.append(table(["membre", "score"], value, limit))
            elif isinstance(value, list):
                results.append(table(["valeur"], [[v] for v in value], limit))
            else:
                results.append(table(["réponse"], [[value]]))
        return results

    def schema(self):
        keys = []
        for key in self.conn.scan_iter(count=200):
            keys.append(key)
            if len(keys) >= 500:
                break
        pipe = self.conn.pipeline()
        for key in keys:
            pipe.type(key)
        return sorted(({"schema": "", "name": text(k), "type": text(t), "columns": []}
                       for k, t in zip(keys, pipe.execute())), key=lambda item: item["name"])

    def close(self):
        self.conn.close()


class MongoSession(Other):
    def __init__(self, cfg, client=None):
        super().__init__(cfg)
        try:
            import pymongo
            from bson import json_util
        except ImportError:
            raise ValueError("Pilote manquant : pip install pymongo")
        if not cfg.get("database"):
            raise ValueError("Indiquez le nom de la base MongoDB.")
        self.json = json_util
        self.client = client or pymongo.MongoClient(
            host=cfg.get("host") or "localhost", port=int(cfg.get("port") or 27017),
            username=cfg.get("user") or None, password=cfg.get("password") or None,
            authSource="admin", tls=cfg.get("sslmode") == "require", serverSelectionTimeoutMS=8000)
        self.db = self.client[cfg["database"]]
        self.db.list_collection_names()

    def execute(self, source, limit, timeout):
        command = self.json.loads(source.strip().rstrip(";"))
        if not isinstance(command, dict) or not command:
            raise ValueError('Écrivez une commande JSON, par exemple {"find": "clients"}')
        name = next(iter(command))
        if self.readonly:
            writes = any("$out" in s or "$merge" in s for s in command.get("pipeline", []))
            if name not in ("find", "aggregate", "count", "distinct", "listCollections") or writes:
                raise ValueError("Lecture seule : commande refusée.")
        options = {"maxTimeMS": int(timeout * 1000)} if timeout else {}
        if name == "find":
            cursor = self.db[command["find"]].find(command.get("filter") or {}, command.get("projection"))
            if command.get("sort"):
                cursor = cursor.sort(list(command["sort"].items()))
            wanted = command.get("limit") or 0
            cap = limit + 1 if limit else 0
            cursor = cursor.skip(command.get("skip") or 0).limit(min(wanted, cap) if wanted and cap else wanted or cap)
            if timeout:
                cursor = cursor.max_time_ms(options["maxTimeMS"])
            documents = list(cursor)
        elif name == "aggregate":
            cursor = self.db[command["aggregate"]].aggregate(command["pipeline"], **options)
            documents = []
            for document in cursor:
                documents.append(document)
                if limit and len(documents) > limit:
                    break
        else:
            documents = [self.db.command(command)]
        columns = list(dict.fromkeys(k for d in documents for k in d))

        def plain(value):
            if value is None or isinstance(value, (bool, int, float, str)):
                return value
            return self.json.dumps(value, ensure_ascii=False)

        return [table(columns or ["résultat"], [[plain(d.get(c)) for c in columns] for d in documents], limit)]

    def schema(self):
        found = []
        for name in sorted(self.db.list_collection_names()):
            sample = self.db[name].find_one() or {}
            found.append({"schema": "", "name": name, "type": "collection", "columns": [
                {"name": k, "type": type(v).__name__, "pk": k == "_id"} for k, v in sample.items()]})
        return found

    def close(self):
        self.client.close()


class RedshiftSession(app.Session):
    """Variante de PostgreSQL. Non testée contre un vrai cluster Redshift."""

    def __init__(self, cfg):
        if cfg.get("readonly"):
            raise ValueError("Redshift : pour la lecture seule, utilisez un compte qui n'a que ce droit.")
        super().__init__({**cfg, "kind": "postgresql", "port": cfg.get("port") or 5439})
        self.redshift = True

    def schema(self):
        sql = """SELECT c.table_schema, c.table_name, t.table_type, c.column_name, c.data_type
                 FROM information_schema.columns c
                 JOIN information_schema.tables t ON t.table_schema=c.table_schema AND t.table_name=c.table_name
                 WHERE c.table_schema NOT IN ('pg_catalog','information_schema')
                 ORDER BY c.table_schema, c.table_name, c.ordinal_position"""
        tables = {}
        for schema, name, kind, column, ctype in self.run(sql, 0, 30)["results"][0]["rows"]:
            entry = tables.setdefault((schema, name), {"schema": schema, "name": name, "columns": [],
                                                       "type": "view" if kind == "VIEW" else "table"})
            entry["columns"].append({"name": column, "type": ctype, "pk": False})
        return list(tables.values())


FACTORY = {"redis": RedisSession, "mongodb": MongoSession, "redshift": RedshiftSession}


def make_session(cfg):
    return FACTORY.get(cfg.get("kind"), app.Session)(cfg)


def activity(session, data):
    sections = []

    def add(title, columns, rows):
        sections.append({"title": title, "columns": columns, "rows": [[app.cell(v) for v in r] for r in rows]})

    if session.kind == "redis":
        info = session.conn.info()
        wanted = ("redis_version", "uptime_in_seconds", "connected_clients", "used_memory_human",
                  "instantaneous_ops_per_sec", "keyspace_hits", "keyspace_misses", "evicted_keys")
        add("Serveur", ["mesure", "valeur"], [[k, info.get(k)] for k in wanted])
        return sections
    if session.kind == "mongodb":
        status = session.db.command("serverStatus")
        add("Serveur", ["mesure", "valeur"], [["version", status.get("version")], ["uptime (s)", status.get("uptime")],
            ["connexions", status.get("connections", {}).get("current")], ["opérations", str(status.get("opcounters"))]])
        return sections
    if getattr(session, "redshift", False):
        raise ValueError("Tableau de bord non disponible pour Redshift.")
    conn = session.open()  # connexion séparée : fonctionne même si une requête tourne
    try:
        def query(title, sql):
            cur = conn.cursor()
            try:
                cur.execute(sql)
                add(title, [d[0] for d in cur.description], cur.fetchall())
            except Exception as error:
                add(title, ["indisponible"], [[str(error).splitlines()[0]]])
            finally:
                cur.close()

        if session.kind == "sqlite":
            for pragma in ("page_count", "page_size", "freelist_count", "journal_mode", "quick_check"):
                query(pragma, "PRAGMA " + pragma)
        elif session.kind == "postgresql":
            query("Requêtes en cours", """SELECT pid AS id, usename, state, round(extract(epoch FROM now()-query_start)) AS secondes,
                  left(query, 300) AS requete FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() ORDER BY query_start""")
            query("Sessions bloquées", """SELECT pid AS id, pg_blocking_pids(pid)::text AS bloquee_par, left(query, 300) AS requete
                  FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid))>0""")
            query("Parcours séquentiels", """SELECT relname AS table, seq_scan, idx_scan, n_live_tup AS lignes
                  FROM pg_stat_user_tables ORDER BY seq_tup_read DESC LIMIT 10""")
            query("Requêtes les plus coûteuses (pg_stat_statements)", """SELECT calls, round(total_exec_time) AS total_ms,
                  round(mean_exec_time::numeric,2) AS moyenne_ms, left(query,300) AS requete FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 10""")
        else:
            query("Requêtes en cours", """SELECT id, user, db, command, time AS secondes, state, LEFT(info,300) AS requete
                  FROM information_schema.processlist WHERE id<>CONNECTION_ID()""")
            query("Compteurs", """SHOW GLOBAL STATUS WHERE variable_name IN ('Uptime','Threads_connected','Threads_running',
                  'Questions','Slow_queries','Innodb_row_lock_waits','Created_tmp_disk_tables')""")
            query("Requêtes les plus coûteuses", """SELECT count_star AS appels, ROUND(sum_timer_wait/1e9) AS total_ms,
                  LEFT(digest_text,300) AS requete FROM performance_schema.events_statements_summary_by_digest
                  ORDER BY sum_timer_wait DESC LIMIT 10""")
    finally:
        conn.close()
    return sections


def kill(session, data):
    if session.readonly:
        raise ValueError("Connexion en lecture seule.")
    if session.kind not in ("postgresql", "mysql") or getattr(session, "redshift", False):
        raise ValueError("Non pris en charge pour ce moteur.")
    conn = session.open()
    try:
        cur = conn.cursor()
        ident = int(data["query"])
        cur.execute(f"SELECT pg_cancel_backend({ident})" if session.kind == "postgresql" else f"KILL QUERY {ident}")
        cur.close()
    finally:
        conn.close()
    return {}


SESSION = {"activity": activity, "kill": kill}
