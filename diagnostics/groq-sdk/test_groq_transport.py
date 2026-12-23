import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from groq_transport import call_groq, MODEL


class Handler(BaseHTTPRequestHandler):
    seen = []
    status = 200
    headers = {}
    payload = {}

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        Handler.seen.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        data = json.dumps(Handler.payload).encode("utf-8")
        self.send_response(Handler.status)
        for key, value in Handler.headers.items():
            self.send_header(key, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class GroqTransportTests(unittest.TestCase):
    def setUp(self):
        Handler.seen = []
        Handler.status = 200
        Handler.headers = {}
        Handler.payload = {
            "id": "chatcmpl-test",
            "choices": [{"message": {"content": "{\"ok\":true}"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        }
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}/v1"

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.server.server_close()

    def test_sdk_success_and_request_shape(self):
        result = call_groq("local-test-key", [{"role": "user", "content": "test"}], 5, 123,
                           base_url=self.base_url, max_retries=0)
        raw, usage, attempts, response_id = result
        self.assertEqual(json.loads(raw), {"ok": True})
        self.assertEqual(usage["total_tokens"], 30)
        self.assertEqual(attempts, 1)
        self.assertEqual(response_id, "chatcmpl-test")
        self.assertEqual(Handler.seen[0]["auth"], "Bearer local-test-key")
        self.assertEqual(Handler.seen[0]["body"]["model"], MODEL)
        self.assertEqual(Handler.seen[0]["path"], "/v1/chat/completions")

    def test_403_cloudflare_1010_is_reported_and_not_retried(self):
        Handler.status = 403
        Handler.headers = {"CF-Ray": "test-ray-1010-SJC"}
        Handler.payload = {"error": "error code: 1010"}
        with self.assertRaisesRegex(RuntimeError, "test-ray-1010-SJC"):
            call_groq("local-test-key", [{"role": "user", "content": "test"}], 5, 123,
                      base_url=self.base_url, max_retries=5)
        self.assertEqual(len(Handler.seen), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
