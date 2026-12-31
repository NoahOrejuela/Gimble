"""A stand-in model server, so harness runs are repeatable and need no real model.

It speaks just enough of the OpenAI chat API for Reins. Asked to open a program that the tool list offers, it calls
open_app; otherwise it says it cannot help. Every request is kept, so the grader can see what the harness sent.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class StandIn:
    def __init__(self):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
                outer.requests.append(body)
                message = outer.reply(body)
                self.send_response(200)
                if not body.get("stream"):
                    self.send_header("content-type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"choices": [{"message": {"role": "assistant", **message}}]}).encode())
                    return
                self.send_header("content-type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": message}]}).encode()
                                 + b"\n\ndata: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def reply(body):
        said = next((m["content"] for m in reversed(body.get("messages", [])) if m["role"] == "user"), "")
        for tool in body.get("tools", []):
            fn = tool["function"]
            if fn["name"] != "open_app":
                continue
            for name in fn["parameters"]["properties"]["name"].get("enum", []):
                if name != "other" and name in str(said).lower():
                    return {"tool_calls": [{"index": 0, "id": "call_0", "type": "function", "function": {
                        "name": "open_app", "arguments": json.dumps({"name": name})}}]}
        return {"content": "I can't help with that."}

    def close(self):
        self.server.shutdown()
        self.server.server_close()
