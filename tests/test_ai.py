import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from support import session

import ai

SEEN = []


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        SEEN.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        body = json.dumps({"content": [{"type": "text", "text": "Voici :\n```sql\nSELECT 1;\n```"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Assistant(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        ai.save_settings({"provider": "anthropic", "model": "m", "key": "k",
                          "base": f"http://127.0.0.1:{cls.server.server_address[1]}/v1"})

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        SEEN.clear()
        ai.toggle({"enabled": True})

    def test_disabled_sends_nothing(self):
        ai.toggle({"enabled": False})
        for call in (lambda: ai.assist(session(), {"task": "generate", "question": "x"}),
                     lambda: ai.chat(session(), {"messages": [{"role": "user", "content": "x"}]})):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(SEEN, [])

    def test_structure_is_sent_without_rows(self):
        self.assertEqual(ai.assist(session(), {"task": "generate", "question": "noms"})["sql"], "SELECT 1;")
        sent = json.dumps(SEEN[0])
        self.assertIn("main.clients", sent)
        self.assertNotIn("SECRET-LIGNE", sent)

    def test_chat_keeps_recent_history(self):
        messages = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(31)]
        messages.append({"role": "system", "content": "intrus"})
        ai.chat(session(), {"messages": messages})
        sent = SEEN[0]["messages"]
        self.assertLessEqual(len(sent), 12)
        self.assertEqual((sent[0]["role"], sent[-1]["content"]), ("user", "m30"))
        self.assertNotIn("intrus", json.dumps(sent))


if __name__ == "__main__":
    unittest.main()
