import io
import json
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from raw_chat import chat, stream_reply


class RawChatTests(unittest.TestCase):
    def setUp(self):
        requests = self.requests = []
        self.release = release = threading.Event()

        class Endpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, self.headers["Authorization"], payload))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for text in ("hel", "lo"):
                    event = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}
                    self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
                    self.wfile.flush()
                    if payload["messages"][-1]["content"] == "pause":
                        release.wait(5)
                if payload["messages"][-1]["content"] != "truncate":
                    self.wfile.write(b'data: {"type":"message_stop"}\n\n')

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Endpoint)
        self.url = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.addCleanup(release.set)

    def test_chat_payload_and_history(self):
        prompt = '  $HOME "café"  '
        output, errors = io.StringIO(), io.StringIO()
        with patch("builtins.input", side_effect=[prompt, "truncate", "follow-up", "/exit"]), \
                redirect_stdout(output), redirect_stderr(errors):
            chat(self.url, "private-key", 70, "Be concise.")
        self.assertIn("Model> hello", output.getvalue())
        self.assertIn("before the reply finished", errors.getvalue())
        self.assertNotIn("private-key", output.getvalue() + errors.getvalue())
        path, authorization, payload = self.requests[-1]
        self.assertEqual((path, authorization), ("/v1/messages", "Bearer private-key"))
        self.assertEqual(payload, {
            "model": "session-model", "stream": True, "max_tokens": 70, "system": "Be concise.",
            "messages": [{"role": "user", "content": prompt}, {"role": "assistant", "content": "hello"},
                         {"role": "user", "content": "follow-up"}],
        })

    def test_no_default_system_message(self):
        with patch("builtins.input", side_effect=["hello", "/exit"]), redirect_stdout(io.StringIO()):
            chat(self.url, "key", 50, "")
        self.assertNotIn("system", self.requests[0][2])

    def test_text_arrives_before_message_stop(self):
        stream = stream_reply(self.url, "key", {"messages": [{"role": "user", "content": "pause"}]})
        self.assertEqual(next(stream), "hel")
        self.release.set()
        self.assertEqual(list(stream), ["lo"])
