"""OpenSearch et Elasticsearch contre un faux serveur (le vrai serveur est testé dans test_search_real.py)."""
import json
import unittest
from http.server import BaseHTTPRequestHandler

import support  # noqa: F401  (prépare le dossier personnel et les imports)
import engines
from test_browser import serve

SEEN = []


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle_any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        SEEN.append((self.command, self.path, body, self.headers.get("Authorization")))
        path = self.path.split("?")[0]
        status, data = 200, {"acknowledged": True}
        if path == "/":
            data = {"version": {"number": "2.19.0", "distribution": "opensearch"}}
        elif path.endswith("/_mapping"):
            data = {"clients": {"mappings": {"properties": {"nom": {"type": "text"},
                    "adresse": {"properties": {"ville": {"type": "keyword"}}}}}}, ".interne": {"mappings": {}}}
        elif path.endswith("/_search"):
            data = {"hits": {"total": {"value": 1}, "hits": [
                        {"_index": "clients", "_id": "1", "_score": 1.0, "_source": {"nom": "Alice", "tags": ["a"]}}]},
                    "aggregations": {"villes": {"buckets": [{"key": "Lyon", "doc_count": 3, "total": {"value": 7}}]}}}
        elif path == "/_plugins/_sql":
            data = {"schema": [{"name": "nom", "type": "text"}], "datarows": [["Alice"], ["Bob"], ["Eve"]]}
        elif path == "/_cat/indices":
            data = [{"index": "clients", "docs.count": "3"}, {"index": ".interne"}]
        elif path == "/_cat/nodes":
            status, data = 403, {"error": {"type": "security_exception", "reason": "no permissions"}}
        elif path == "/ailleurs":
            self.send_response(302)
            self.send_header("Location", "/vole")
            self.end_headers()
            return
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = handle_any


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = serve(Fake)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def connect(self, **options):
        return engines.make_session({"kind": "opensearch", "host": "127.0.0.1", "port": self.server.server_port,
                                     "user": "admin", "password": "secret", **options})

    def test_search_and_aggregations(self):
        results = self.connect().run('# commentaire\nGET clients/_search\n{"size": 1}')["results"]
        self.assertEqual(results[0]["columns"], ["villes.key", "villes.doc_count", "villes.total"])
        self.assertEqual(results[0]["rows"], [["Lyon", 3, 7]])
        self.assertEqual(results[1]["columns"], ["_id", "nom", "tags", "_index", "_score"])
        self.assertEqual(results[1]["rows"][0][:3], ["1", "Alice", '["a"]'])
        self.assertTrue(SEEN[-1][3].startswith("Basic "))

    def test_sql_schema_and_activity(self):
        s = self.connect()
        result = s.run("SELECT nom FROM clients;", limit=2)["results"][0]
        self.assertEqual((result["rows"], result["truncated"]), ([["Alice"], ["Bob"]], True))
        self.assertEqual(json.loads(SEEN[-1][2]), {"query": "SELECT nom FROM clients"})
        schema = s.schema()
        self.assertEqual([t["name"] for t in schema], ["clients"])
        self.assertEqual([c["name"] for c in schema[0]["columns"]], ["_id", "nom", "adresse.ville"])
        sections = {x["title"]: x for x in engines.activity(s, {})}
        self.assertEqual(len(sections["Index"]["rows"]), 1)
        self.assertEqual(sections["Nœuds"]["columns"], ["indisponible"])

    def test_readonly_refuses_writes_before_sending_anything(self):
        s = self.connect(readonly=True)
        s.run('POST /clients/_search\n{}\nGET _cat/indices\nPOST _plugins/_sql\n{"query": "select 1"}')
        for request in ("DELETE /clients", "PUT /clients/_doc/1\n{}", "POST /clients/_delete_by_query\n{}",
                        "POST /clients/_doc/_search\n{}", "POST /_scripts/_search\n{}",
                        "POST /clients/%5Fdoc/_search\n{}", "POST /_bulk\n{\"delete\": {}}", "GET /clients/_flush",
                        'POST _plugins/_sql\n{"query": "DELETE FROM clients"}'):
            SEEN.clear()
            with self.assertRaisesRegex(ValueError, "Lecture seule", msg=request):
                s.run("GET /clients/_search\n" + request)
            self.assertEqual(SEEN, [], request)

    def test_bad_input_and_redirects(self):
        s = self.connect()
        SEEN.clear()
        with self.assertRaisesRegex(ValueError, "JSON invalide"):
            s.run("DELETE /clients\nPOST /clients/_search\n{oups}")
        self.assertEqual(SEEN, [])  # la suppression n'est pas partie
        with self.assertRaisesRegex(ValueError, "302"):
            s.run("GET /ailleurs")
        self.assertNotIn("/vole", [r[1] for r in SEEN])
        for host in ("a/b", "user@evil", "ftp://x"):
            with self.assertRaises(ValueError):
                self.connect(host=host)
        with self.assertRaisesRegex(ValueError, "SSH"):
            self.connect(ssh_host="rebond")

    def test_api_key(self):
        self.connect(user="", password="abc==")
        self.assertEqual(SEEN[-1][3], "ApiKey abc==")


if __name__ == "__main__":
    unittest.main()
