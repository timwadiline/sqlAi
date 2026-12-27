"""Lot 3 : Redshift, Redis, MongoDB, OpenSearch, Elasticsearch et tableau de bord de performance."""
import base64
import http.client
import json
import re
import shlex
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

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


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # l'identifiant ne doit suivre aucune redirection
        return None


HTTP_LINE = re.compile(r"(GET|POST|PUT|DELETE|HEAD)\s+(\S+)\s*$", re.I)
SQL_START = re.compile(r"(select|show|describe)\b", re.I)


def parse_requests(source):
    """Découpe le texte de l'éditeur : « GET /index/_search » suivi d'un corps JSON facultatif."""
    requests = []
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(("#", "//")):
            continue
        match = HTTP_LINE.match(stripped)
        if match:
            requests.append([match[1].upper(), match[2], []])
        elif stripped:
            if not requests:
                raise ValueError("Commencez par une ligne comme « GET /mon-index/_search », ou par SELECT.")
            requests[-1][2].append(line)
    parsed = []
    for method, path, lines in requests:
        bulk = path.split("?")[0].rstrip("/").endswith(("_bulk", "_msearch"))
        body = "\n".join(lines) + ("\n" if bulk else "") if lines else None
        if body and not bulk:
            try:
                json.loads(body)
            except ValueError as error:
                raise ValueError(f"JSON invalide après « {method} {path} » : {error}")
        parsed.append((method, "/" + path.lstrip("/"), body))
    return parsed


def is_read(method, path, body):
    """Lecture seule : liste blanche. Le chemin est comparé segment par segment, car
    « POST /index/_doc/_search » créerait un document nommé _search."""
    parts = [urllib.parse.unquote(p) for p in path.split("?")[0].split("/") if p]
    if any(p in (".", "..") or "/" in p for p in parts):
        return False
    if method in ("GET", "HEAD"):
        return not {"_flush", "_refresh", "_forcemerge"} & set(parts)
    if method != "POST":
        return False
    if parts in (["_sql"], ["_plugins", "_sql"]):
        try:
            return bool(SQL_START.match(json.loads(body)["query"].lstrip()))
        except (ValueError, KeyError, TypeError, AttributeError):
            return False
    if parts == ["_plugins", "_ppl"]:
        return True
    if parts and (not parts[0].startswith("_") or parts[0] == "_all"):
        if len(parts) == 3 and parts[1] == "_explain":
            return True
        parts = parts[1:]
    return parts in (["_search"], ["_count"], ["_msearch"], ["_mget"], ["_analyze"], ["_field_caps"],
                     ["_validate", "query"], ["_search", "scroll"], ["_search", "template"])


def compact(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def records(items, limit, first=()):
    columns = list(dict.fromkeys([*first, *(k for item in items for k in item)]))
    return table(columns or ["résultat"], [[compact(item.get(c)) for c in columns] for item in items], limit)


def tabulate(data, limit):
    """Transforme une réponse JSON en un ou plusieurs tableaux."""
    if isinstance(data, list):
        if all(isinstance(item, dict) for item in data):
            return [records(data, limit)]
        return [table(["valeur"], [[compact(v)] for v in data], limit)]
    if not isinstance(data, dict):
        return [table(["réponse"], [[line] for line in str(data).splitlines()], limit)]
    hits = data.get("hits")
    if isinstance(hits, dict) and isinstance(hits.get("hits"), list):
        documents = []
        for hit in hits["hits"]:
            source = hit.get("_source") or {k: v[0] if len(v) == 1 else v for k, v in (hit.get("fields") or {}).items()}
            documents.append({"_id": hit.get("_id"), **source, "_index": hit.get("_index"), "_score": hit.get("_score")})
        columns = list(dict.fromkeys(["_id", *(k for d in documents for k in d if k not in ("_index", "_score")),
                                      "_index", "_score"]))
        results = []
        for name, value in (data.get("aggregations") or {}).items():
            buckets = value.get("buckets") if isinstance(value, dict) else None
            if isinstance(buckets, dict):
                buckets = [{"key": key, **bucket} for key, bucket in buckets.items()]
            rows = buckets if buckets is not None else [value]
            rows = [{k: v["value"] if isinstance(v, dict) and "value" in v else v for k, v in row.items()} for row in rows]
            result = records(rows, limit)
            result["columns"] = [f"{name}.{c}" for c in result["columns"]]
            results.append(result)
        if documents or not results:
            results.append(records(documents, limit, columns))
        return results
    return [table(["champ", "valeur"], [[k, compact(v)] for k, v in data.items()], limit)]


def flatten(properties, prefix=""):
    for name, spec in (properties or {}).items():
        if "properties" in spec:
            yield from flatten(spec["properties"], prefix + name + ".")
        else:
            yield {"name": prefix + name, "type": spec.get("type", "object"), "pk": False}


class SearchSession(Other):
    """OpenSearch et Elasticsearch par leur API web : aucun pilote à installer."""

    def __init__(self, cfg):
        super().__init__(cfg)
        host = (cfg.get("host") or "localhost").strip().rstrip("/")
        scheme = "https" if cfg.get("sslmode") == "require" else "http"
        if "://" in host:
            given, host = host.split("://", 1)
            if given not in ("http", "https") or (scheme == "https" and given != "https"):
                raise ValueError("Adresse non valable : utilisez http:// ou https:// (https si SSL est exigé).")
            scheme = given
        if not host or any(c in host for c in "/@?# "):
            raise ValueError("Hôte non valable : indiquez seulement un nom ou une adresse.")
        if host.count(":") > 1 and not host.startswith("["):
            host = f"[{host}]"
        self.url = f"{scheme}://{host}:{int(cfg.get('port') or 9200)}"
        self.headers = {"Accept": "application/json"}
        user, password = cfg.get("user") or "", cfg.get("password") or ""
        if user:
            self.headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        elif password:  # sans utilisateur, le mot de passe est une clé d'API Elasticsearch
            self.headers["Authorization"] = "ApiKey " + password
        handlers = [NoRedirect, urllib.request.ProxyHandler({})]
        if scheme == "https":  # le certificat est toujours vérifié
            context = ssl.create_default_context()
            if cfg.get("ssl_ca"):
                context.load_verify_locations(str(Path(cfg["ssl_ca"]).expanduser()))
            else:
                try:
                    import certifi
                    context.load_verify_locations(certifi.where())
                except ImportError:
                    pass
            handlers.append(urllib.request.HTTPSHandler(context=context))
        self.opener = urllib.request.build_opener(*handlers)
        self.flavor, self.version = self.kind, None
        status, data = self.send("GET", "/", timeout=10, accept=(403,))
        if status != 403:  # un compte limité à quelques index n'a pas toujours le droit de lire « / »
            version = data.get("version") if isinstance(data, dict) else None
            if not isinstance(version, dict):
                raise ValueError(f"{self.url} ne répond pas comme un serveur OpenSearch ou Elasticsearch.")
            self.version = version.get("number")
            self.flavor = "opensearch" if version.get("distribution") == "opensearch" else "elasticsearch"

    def send(self, method, path, body=None, timeout=30, accept=()):
        headers = dict(self.headers)
        if body is not None:
            bulk = path.split("?")[0].rstrip("/").endswith(("_bulk", "_msearch"))
            headers["Content-Type"] = "application/x-ndjson" if bulk else "application/json"
        url = self.url + urllib.parse.quote(path, safe="/?&=%,*:+-._~!$'()@;")
        request = urllib.request.Request(url, body.encode() if body is not None else None, headers, method=method)
        try:
            with self.opener.open(request, timeout=timeout + 5 if timeout else 300) as response:
                status, raw, kind = response.status, response.read(), response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as error:
            status, raw, kind = error.code, error.read(), error.headers.get("Content-Type", "")
            if status not in accept:
                raise ValueError(self.explain(status, raw))
        except ssl.SSLCertVerificationError as error:
            raise ValueError(self.untrusted(error))
        except urllib.error.URLError as error:
            if isinstance(error.reason, ssl.SSLCertVerificationError):
                raise ValueError(self.untrusted(error.reason))
            raise ValueError(f"Serveur injoignable ({self.url}) : {error.reason}. Vérifiez l'hôte, le port et SSL.")
        except (OSError, http.client.HTTPException) as error:
            raise ValueError(f"Échange interrompu avec {self.url} : {error}. Vérifiez SSL (http ou https).")
        content = raw.decode("utf-8", "replace")
        if "json" in kind and content:
            return status, json.loads(content)
        return status, content

    def untrusted(self, error):
        return (f"Certificat non reconnu : {error.verify_message}. Pour un certificat auto-signé, indiquez le fichier "
                "de l'autorité dans « Certificat CA ».")

    def explain(self, status, raw):
        try:
            error = json.loads(raw)["error"]
            if isinstance(error, dict):
                error = " : ".join(str(error[k]) for k in ("type", "reason", "details") if error.get(k))
        except (ValueError, KeyError, TypeError):
            error = raw.decode("utf-8", "replace")[:300].strip()
        hint = {401: "Identifiants refusés. ", 403: "Droits insuffisants. "}.get(status, "")
        return f"{hint}Erreur {status} : {error or 'sans détail'}"

    def execute(self, source, limit, timeout):
        lines = [l for l in source.splitlines() if l.strip() and not l.strip().startswith(("#", "//", "--"))]
        if not lines:
            return []
        if SQL_START.match(lines[0].strip()):
            return [self.sql("\n".join(lines).strip().rstrip(";"), limit, timeout)]
        requests = parse_requests(source)
        if self.readonly:
            for method, path, body in requests:  # tout vérifier avant d'envoyer quoi que ce soit
                if not is_read(method, path, body):
                    raise ValueError(f"Lecture seule : {method} {path} refusé.")
        results = []
        for method, path, body in requests:
            route, _, query = path.partition("?")
            if route.startswith("/_cat") and "format=" not in query:
                path += ("&" if query else "?") + "format=json"
            status, data = self.send(method, path, body, timeout, accept=(404,) if method == "HEAD" else ())
            results += [table(["réponse"], [[status]])] if method == "HEAD" else tabulate(data, limit)
        return results

    def sql(self, query, limit, timeout):
        if self.flavor == "opensearch":
            data = self.send("POST", "/_plugins/_sql", json.dumps({"query": query}), timeout)[1]
            columns = [c.get("alias") or c["name"] for c in data["schema"]]
            rows, cursor = data["datarows"], None
        else:
            body = {"query": query, **({"fetch_size": min(limit + 1, 10000)} if limit else {})}
            data = self.send("POST", "/_sql", json.dumps(body), timeout)[1]
            columns, rows, cursor = [c["name"] for c in data["columns"]], data["rows"], data.get("cursor")
            if cursor:
                self.send("POST", "/_sql/close", json.dumps({"cursor": cursor}), timeout)
        result = table(columns, [[compact(v) for v in r] for r in rows], limit)
        result["truncated"] = result["truncated"] or bool(cursor)
        return result

    def schema(self):
        pattern = (self.cfg.get("database") or "*").strip()
        if "/" in pattern or "?" in pattern:
            raise ValueError("Filtre d'index non valable.")
        mappings = self.send("GET", f"/{pattern}/_mapping")[1]
        found = []
        for name, value in sorted(mappings.items()):
            if name.startswith(".") and not pattern.startswith("."):
                continue  # index internes
            columns = [{"name": "_id", "type": "keyword", "pk": True},
                       *flatten(value.get("mappings", {}).get("properties"))]
            found.append({"schema": "", "name": name, "type": "index", "columns": columns})
        return found

    def activity(self, add):
        for title, path, columns in (
                ("Santé du cluster", "/_cluster/health", None),
                ("Nœuds", "/_cat/nodes?format=json&h=name,node.role,heap.percent,ram.percent,cpu,load_1m",
                 ["name", "node.role", "heap.percent", "ram.percent", "cpu", "load_1m"]),
                ("Index", "/_cat/indices?format=json&h=index,health,status,docs.count,store.size,pri,rep",
                 ["index", "health", "status", "docs.count", "store.size", "pri", "rep"])):
            try:
                data = self.send("GET", path, timeout=15)[1]
            except ValueError as error:  # droits insuffisants sur cette partie seulement
                add(title, ["indisponible"], [[str(error)]])
                continue
            if columns is None:
                add(title, ["mesure", "valeur"], [[k, v] for k, v in data.items()])
            else:
                add(title, columns, [[item.get(c) for c in columns] for item in data
                                     if not str(item.get("index", "")).startswith(".")])

    def close(self):
        pass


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


FACTORY = {"redis": RedisSession, "mongodb": MongoSession, "redshift": RedshiftSession,
           "opensearch": SearchSession, "elasticsearch": SearchSession}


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
    if isinstance(session, SearchSession):
        session.activity(add)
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


def diagnose(session, data):
    """Connexions, problèmes et pistes de réglage. Lecture seule : rien n'est appliqué."""
    if session.kind not in ("sqlite", "postgresql", "mysql") or getattr(session, "redshift", False):
        raise ValueError("Diagnostic disponible pour SQLite, PostgreSQL et MySQL/MariaDB.")
    findings, tables, skipped = [], [], []
    conn = session.open()

    def rows(sql):
        cur = conn.cursor()
        try:
            cur.execute(sql)
            return cur.fetchall()
        finally:
            cur.close()

    def found(level, title, detail, advice, sql=""):
        findings.append({"level": level, "title": title, "detail": detail, "advice": advice, "sql": sql})

    def check(name, function):
        try:
            function()
        except Exception as error:  # droits insuffisants, version différente...
            skipped.append(f"{name} : {str(error).splitlines()[0][:150]}")

    def show(title, columns, values):
        tables.append({"title": title, "columns": columns, "rows": [[app.cell(v) for v in r] for r in values]})

    def mark(name):
        quote = "`" if session.kind == "mysql" else '"'
        return quote + str(name).replace(quote, quote * 2) + quote

    def usage(used, limit):
        ratio = used / limit if limit else 0
        if ratio >= 0.8:
            found("critique" if ratio >= 0.9 else "attention", "Limite de connexions bientôt atteinte",
                  f"{used} connexions sur {limit}.", "Vérifiez la taille des pools de vos applications avant "
                  "d'augmenter max_connections : chaque connexion consomme de la mémoire.")

    def sqlite():
        def integrity():
            result = rows("PRAGMA quick_check")[0][0]
            if result != "ok":
                found("critique", "Fichier endommagé", result, "Restaurez une sauvegarde.")
            broken = rows("PRAGMA foreign_key_check")
            if broken:
                found("attention", "Références cassées", f"{len(broken)} ligne(s) pointent vers une ligne absente.",
                      "Corrigez les données.", "PRAGMA foreign_key_check;")

        def indexes():
            for (table,) in rows("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
                literal = "'" + table.replace("'", "''") + "'"
                columns = rows(f"SELECT name, pk FROM pragma_table_info({literal})")
                keys = [name for name, pk in sorted(columns, key=lambda c: c[1]) if pk]
                if not keys:
                    found("info", f"Table sans clé primaire : {table}", "Ses lignes sont difficiles à modifier.",
                          "Ajoutez une clé primaire.")
                first = {keys[0]} if keys else set()
                for index in rows(f"SELECT name FROM pragma_index_list({literal})"):
                    info = rows("SELECT name FROM pragma_index_info('" + index[0].replace("'", "''") + "') ORDER BY seqno")
                    first.update(r[0] for r in info[:1])
                for (column,) in rows(f'SELECT "from" FROM pragma_foreign_key_list({literal}) WHERE seq=0'):
                    if column not in first:
                        found("attention", f"Clé étrangère sans index : {table}.{column}",
                              "Les jointures et suppressions peuvent parcourir toute la table.", "Créez un index.",
                              f"CREATE INDEX {mark('ix_' + table + '_' + column)} ON {mark(table)} ({mark(column)});")

        def storage():
            pages, free = rows("PRAGMA page_count")[0][0], rows("PRAGMA freelist_count")[0][0]
            mode = rows("PRAGMA journal_mode")[0][0]
            show("Fichier", ["pages", "pages libres", "journal"], [[pages, free, mode]])
            if pages > 100 and free / pages > 0.2:
                found("attention", "Espace perdu dans le fichier", f"{free} pages libres sur {pages}.",
                      "Compactez la base (hors des heures d'utilisation).", "VACUUM;")
            if mode != "wal":
                found("info", "Journal en mode " + mode, "Les écritures bloquent les lectures.",
                      "Le mode WAL aide si plusieurs programmes utilisent la base.", "PRAGMA journal_mode=WAL;")

        for name, function in (("intégrité", integrity), ("index", indexes), ("stockage", storage)):
            check(name, function)

    def postgresql():
        def connections():
            show("Connexions au serveur", ["application", "utilisateur", "base", "état", "nombre"], rows(
                """SELECT coalesce(nullif(application_name,''),'?'), usename, datname, coalesce(state,'?'), count(*)
                   FROM pg_stat_activity WHERE backend_type='client backend' GROUP BY 1,2,3,4 ORDER BY 5 DESC"""))
            used, limit = rows("""SELECT count(*), current_setting('max_connections')::int
                                  FROM pg_stat_activity WHERE backend_type='client backend'""")[0]
            show("Occupation", ["utilisées", "maximum"], [[used, limit]])
            usage(used, limit)

        def sessions():
            for pid, state, seconds, blockers, query in rows(
                    """SELECT pid, state, extract(epoch FROM now()-coalesce(
                              CASE WHEN state='active' THEN query_start ELSE state_change END, now()))::int,
                              pg_blocking_pids(pid)::text, left(query,200)
                       FROM pg_stat_activity WHERE pid<>pg_backend_pid() AND backend_type='client backend'"""):
                if blockers != "{}":
                    found("critique", f"Session {pid} bloquée", f"Bloquée par {blockers} : {query}",
                          "Terminez (COMMIT ou ROLLBACK) la transaction qui bloque.")
                elif state and state.startswith("idle in transaction") and seconds > 60:
                    found("attention", f"Transaction laissée ouverte (session {pid})", f"Depuis {seconds} s : {query}",
                          "L'application doit faire COMMIT ou ROLLBACK. idle_in_transaction_session_timeout limite la durée.")
                elif state == "active" and seconds > 30:
                    found("attention", f"Requête longue (session {pid})", f"{seconds} s : {query}", "Analysez-la avec Explain.")

        def health():
            hit, read, temp, deadlocks = rows("""SELECT blks_hit, blks_read, temp_files, deadlocks
                                                 FROM pg_stat_database WHERE datname=current_database()""")[0]
            if read > 10000 and hit / (hit + read) < 0.99:
                found("info", "Cache souvent manqué", f"{100 * hit / (hit + read):.1f} % des blocs viennent du cache.",
                      "Envisagez d'augmenter shared_buffers (souvent ~25 % de la mémoire d'un serveur dédié).", "SHOW shared_buffers;")
            if temp > 100:
                found("info", "Fichiers temporaires fréquents", f"{temp} depuis la remise à zéro des statistiques.",
                      "Des tris débordent sur disque. Augmentez work_mem avec prudence : il s'applique à chaque opération.", "SHOW work_mem;")
            if deadlocks:
                found("attention", "Interblocages détectés", f"{deadlocks} au total.",
                      "Modifiez les tables toujours dans le même ordre et gardez des transactions courtes.")

        def table_health():
            for schema, table, seq, idx, live, dead in rows("""SELECT schemaname, relname, seq_scan, coalesce(idx_scan,0),
                    n_live_tup, n_dead_tup FROM pg_stat_user_tables"""):
                full = f"{mark(schema)}.{mark(table)}"
                if live > 10000 and seq > 50 and seq > idx:
                    found("attention", f"Index peut-être manquant : {table}",
                          f"{seq} parcours complets contre {idx} par index, {live} lignes.",
                          "Repérez les colonnes filtrées par vos requêtes, puis vérifiez avec Explain.")
                if dead > 1000 and dead > 0.2 * max(live, 1):
                    found("attention", f"Lignes mortes : {table}", f"{dead} mortes pour {live} vivantes.",
                          "Vérifiez l'autovacuum.", f"VACUUM (ANALYZE) {full};")

        def foreign_keys():
            for schema, table, column in rows("""SELECT n.nspname, c.relname, a.attname FROM pg_constraint k
                    JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace
                    JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.conkey[1]
                    WHERE k.contype='f' AND NOT EXISTS (SELECT 1 FROM pg_index i
                          WHERE i.indrelid=k.conrelid AND i.indkey[0]=k.conkey[1])"""):
                found("attention", f"Clé étrangère sans index : {table}.{column}",
                      "Les jointures et suppressions peuvent parcourir toute la table.", "Créez un index sans bloquer les écritures.",
                      f"CREATE INDEX CONCURRENTLY ON {mark(schema)}.{mark(table)} ({mark(column)});")

        def statistics():
            if not rows("SELECT 1 FROM pg_extension WHERE extname='pg_stat_statements'"):
                found("info", "Requêtes coûteuses non suivies", "pg_stat_statements n'est pas activée.",
                      "Ajoutez-la à shared_preload_libraries, redémarrez, puis créez l'extension.",
                      "CREATE EXTENSION pg_stat_statements;")

        for name, function in (("connexions", connections), ("sessions", sessions), ("santé", health),
                               ("tables", table_health), ("clés étrangères", foreign_keys), ("statistiques", statistics)):
            check(name, function)

    def mysql():
        def server():
            status = dict(rows("SHOW GLOBAL STATUS"))
            variables = dict(rows("SHOW GLOBAL VARIABLES"))
            number = lambda key: float(status.get(key, 0))
            used, limit = int(number("Threads_connected")), int(variables.get("max_connections", 0))
            show("Occupation", ["connectées", "actives", "pic", "maximum"],
                 [[used, status.get("Threads_running"), status.get("Max_used_connections"), limit]])
            usage(used, limit)
            requests = number("Innodb_buffer_pool_read_requests")
            disk = number("Innodb_buffer_pool_reads")
            if requests > 100000 and disk / requests > 0.01:
                found("info", "Cache InnoDB souvent manqué", f"{100 * disk / requests:.1f} % des lectures vont sur disque.",
                      "Envisagez d'augmenter innodb_buffer_pool_size.", "SHOW VARIABLES LIKE 'innodb_buffer_pool_size';")
            temporary = number("Created_tmp_tables")
            if temporary > 1000 and number("Created_tmp_disk_tables") / temporary > 0.25:
                found("info", "Tables temporaires sur disque", "Plus d'un quart débordent sur disque.",
                      "Revoyez les tris et regroupements avant d'augmenter tmp_table_size.")
            if str(variables.get("slow_query_log", "")).upper() in ("OFF", "0"):
                found("info", "Journal des requêtes lentes désactivé", "Les requêtes lentes ne sont pas enregistrées.",
                      "Activez-le le temps d'un diagnostic (droits administrateur).", "SET GLOBAL slow_query_log = 'ON';")

        def connections():
            show("Connexions au serveur", ["utilisateur", "base", "commande", "nombre", "durée max (s)"], rows(
                """SELECT user, coalesce(db,'?'), command, count(*), max(time) FROM information_schema.processlist
                   GROUP BY user, db, command ORDER BY count(*) DESC"""))

        def transactions():
            for ident, state, seconds in rows("""SELECT trx_mysql_thread_id, trx_state, timestampdiff(SECOND, trx_started, now())
                                                 FROM information_schema.innodb_trx"""):
                if state == "LOCK WAIT":
                    found("critique", f"Session {ident} en attente d'un verrou", f"Transaction de {seconds} s.",
                          "Terminez la transaction qui détient le verrou.")
                elif seconds > 60:
                    found("attention", f"Transaction longue (session {ident})", f"Ouverte depuis {seconds} s.",
                          "Faites COMMIT ou ROLLBACK plus tôt.")

        def schema():
            for db, table in rows("""SELECT t.table_schema, t.table_name FROM information_schema.tables t
                    WHERE t.table_type='BASE TABLE' AND t.table_schema=database() AND NOT EXISTS
                      (SELECT 1 FROM information_schema.statistics s WHERE s.table_schema=t.table_schema
                       AND s.table_name=t.table_name AND s.index_name='PRIMARY')"""):
                found("attention", f"Table sans clé primaire : {table}", "InnoDB et la réplication en souffrent.",
                      "Ajoutez une clé primaire.")

        for name, function in (("serveur", server), ("connexions", connections), ("transactions", transactions), ("schéma", schema)):
            check(name, function)

    try:
        {"sqlite": sqlite, "postgresql": postgresql, "mysql": mysql}[session.kind]()
    finally:
        conn.close()
    order = {"critique": 0, "attention": 1, "info": 2}
    return {"findings": sorted(findings, key=lambda f: order[f["level"]]), "tables": tables, "skipped": skipped}


SESSION = {"activity": activity, "kill": kill, "diagnose": diagnose}
