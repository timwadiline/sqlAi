"""Contre un vrai serveur, sans sécurité et jetable. Ignoré sauf si SQLAI_SEARCH_URL est définie."""
import os
import unittest
import urllib.parse

import support  # noqa: F401
import engines

URL = os.environ.get("SQLAI_SEARCH_URL")


@unittest.skipUnless(URL, "SQLAI_SEARCH_URL non définie")
class RealSearch(unittest.TestCase):
    def test_round_trip(self):
        url = urllib.parse.urlsplit(URL)
        cfg = {"kind": os.environ.get("SQLAI_SEARCH_KIND", "opensearch"), "host": url.hostname, "port": url.port}
        s = engines.make_session(cfg)
        self.assertEqual(s.flavor, cfg["kind"])
        s.run("""PUT /clients
{"mappings": {"properties": {"nom": {"type": "keyword"}, "ville": {"type": "keyword"}, "total": {"type": "integer"}}}}
POST /_bulk?refresh=true
{"index": {"_index": "clients", "_id": "1"}}
{"nom": "Alice", "ville": "Lyon", "total": 10}
{"index": {"_index": "clients", "_id": "2"}}
{"nom": "Bob", "ville": "Paris", "total": 20}""")
        try:
            reader = engines.make_session({**cfg, "readonly": True})
            found = reader.run('GET /clients/_search\n{"query": {"term": {"ville": "Lyon"}}}')["results"][0]
            self.assertEqual(found["rows"][0][:2], ["1", "Alice"])
            grouped = reader.run('POST /clients/_search\n{"size": 0, "aggs": {"v": {"terms": {"field": "ville"}}}}')
            self.assertEqual(sorted(r[0] for r in grouped["results"][0]["rows"]), ["Lyon", "Paris"])
            sql = reader.run("SELECT nom FROM clients ORDER BY nom")["results"][0]
            self.assertEqual(sql["rows"], [["Alice"], ["Bob"]])
            self.assertTrue(reader.run("SELECT nom FROM clients ORDER BY nom", limit=1)["results"][0]["truncated"])
            self.assertEqual(reader.run("GET _cat/indices/clients")["results"][0]["columns"].count("index"), 1)
            self.assertIn("ville", [c["name"] for t in reader.schema() if t["name"] == "clients" for c in t["columns"]])
            titles = {x["title"]: x for x in engines.activity(reader, {})}
            self.assertNotIn("indisponible", [c for x in titles.values() for c in x["columns"]])
            with self.assertRaisesRegex(ValueError, "Lecture seule"):
                reader.run("DELETE /clients")
        finally:
            s.run("DELETE /clients")


if __name__ == "__main__":
    unittest.main()
