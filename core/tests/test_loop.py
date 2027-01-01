"""Runs the built gimble against a scripted model, so the loop, the worker and the policy are tested without one.

python3 -m unittest core/tests/test_loop.py   (build first: cmake -B build && cmake --build build)
"""
import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOY = {"toy/__init__.py": "", "toy/__main__.py": "import sys\nprint('toy got', sys.argv[1:], sys.stdin.read())\n",
       "README.md": "# Toy\n\nA toy harness.\n", "settings.toml": "x = 1\n"}


def call(name, **args):
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def finish(status="done", **more):
    return call("finish", status=status, answer=more.pop("answer", {}), message="m", **more)


def as_provider(api, m, n):
    """The same reply as each format gives it, with the signed reasoning that has to come back untouched."""
    calls = [(f"c{n}", c["function"]["name"], c["function"]["arguments"]) for c in m.get("tool_calls") or []]
    if api == "anthropic":
        return {"content": [{"type": "thinking", "thinking": "", "signature": f"s{n}"}]
                + ([{"type": "text", "text": m["content"]}] if m["content"] else [])
                + [{"type": "tool_use", "id": i, "name": f, "input": json.loads(a)} for i, f, a in calls],
                "stop_reason": "tool_use" if calls else "end_turn", "usage": {"input_tokens": 10, "output_tokens": 1}}
    if api == "responses":
        return {"status": "completed", "output": [{"type": "reasoning", "id": f"r{n}", "summary": [], "encrypted_content": f"s{n}"}]
                + ([{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": m["content"]}]}] if m["content"] else [])
                + [{"type": "function_call", "call_id": i, "name": f, "arguments": a} for i, f, a in calls],
                "usage": {"input_tokens": 10, "output_tokens": 1}}
    return {"choices": [{"message": m}], "usage": {"prompt_tokens": 10, "completion_tokens": 1}}


class Loop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for name, text in TOY.items():
            (self.dir / "toy-src" / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / "toy-src" / name).write_text(text)
        self.job = self.dir / "job"
        self.job.mkdir()
        (self.job / "a.txt").write_text("one\n")

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, light, medium=(), mode="light", key="sk-test-1", api="chat", more="", status=200):
        """Run one job. Each script is the list of replies that model gives."""
        self.seen, self.replies = {"light": [], "medium": []}, []
        scripts = {"light": list(light), "medium": list(medium)}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                which = self.path.split("/")[1]
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                outer.seen[which].append({"body": body, "auth": self.headers.get("authorization"),
                                          "path": self.path, "headers": dict(self.headers)})
                reply = scripts[which].pop(0) if scripts[which] else {"role": "assistant", "content": "hm"}
                if which == "light" or "raw" not in reply:
                    reply = as_provider(api if which == "medium" else "chat", reply, len(outer.seen[which]))
                outer.replies.append(reply)
                out = json.dumps(reply.get("raw", reply)).encode()
                self.send_response(status)
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        (self.dir / "gimble.toml").write_text(
            f'[light]\nbase_url = "{base}/light"\nmodel = "l"\n[medium]\nbase_url = "{base}/medium"\nmodel = "m"\n'
            f'api_key_env = "TEST_KEY"\napi = "{api}"\n{more.replace("BASE", base)}\n[limits]\nsteps = 10\n')
        env = {**os.environ, "GIMBLE_STATE": str(self.dir / "state"), "GIMBLE_CONFIG": str(self.dir / "gimble.toml")}
        env.pop("TEST_KEY", None)
        if key:
            env["TEST_KEY"] = key
        done = subprocess.run([ROOT / "build" / ("gimble.exe" if os.name == "nt" else "gimble"), "--mode", mode, "--answer", "answer.json", "--harness",
                               self.dir / "toy-src", "do it"], cwd=self.job, env=env, capture_output=True, text=True,
                              timeout=60, stdin=subprocess.DEVNULL)
        server.shutdown()
        server.server_close()
        self.out = done.stdout + done.stderr
        f = self.job / "answer.json"
        return done.returncode, json.loads(f.read_text()) if f.exists() else None

    def results(self, which="light"):
        return [m["content"] for m in self.seen[which][-1]["body"]["messages"] if m["role"] == "tool"]

    def test_card_edit_run_finish(self):
        code, got = self.go([call("edit", path="a.txt", old="one", new="two"), call("harness", args=["go", "now"], stdin="hi"),
                             *[finish(answer={"n": 2})] * 2])
        self.assertEqual((code, got["status"], got["answer"]), (0, "done", {"n": 2}), self.out)
        self.assertEqual((self.job / "a.txt").read_text(), "two\n")
        self.assertIn("A toy harness.", self.seen["light"][0]["body"]["messages"][0]["content"])
        self.assertIn("toy got ['go', 'now'] hi", self.results()[1])

    def test_costly_steps_are_not_done(self):
        code, got = self.go([call("write", path="../out.txt", content="x"), call("harness", args=["--force"]), call("read", path="/etc/hosts"),
                             finish("needs_approval", action="force it", target="toy")])
        self.assertEqual(code, 3)
        self.assertEqual(got["approval"], {"action": "force it", "target": "toy"})
        self.assertFalse((self.dir / "out.txt").exists())
        self.assertTrue(all("NOT DONE" in r for r in self.results()), self.results())

    def test_first_done_is_compared_with_the_request(self):
        code, got = self.go([call("edit", path="a.txt", old="one", new="two"), finish(answer={"n": 1}), finish(answer={"n": 2})])
        self.assertEqual((code, got["answer"]), (0, {"n": 2}), self.out)
        for part in ("do it", "-one", "+two", '{"n":1}'):
            self.assertIn(part, self.results()[1])

    def test_auto_undoes_light_and_moves_to_medium(self):
        code, got = self.go([call("edit", path="a.txt", old="one", new="bad"), call("write", path="new.txt", content="x"),
                             finish("failed")], [call("read", path="a.txt"), finish(), finish()], mode="auto")
        self.assertEqual((code, got["mode"]), (0, "medium"), self.out)
        self.assertEqual((self.job / "a.txt").read_text(), "one\n")
        self.assertFalse((self.job / "new.txt").exists())
        self.assertEqual(self.seen["medium"][0]["auth"], "Bearer sk-test-1")

    def test_key_stays_out_of_files_and_output(self):
        self.go([], [finish(), finish()], mode="medium")
        kept = [f.read_text() for f in (self.dir / "state").rglob("*") if f.is_file()]
        self.assertFalse(any("sk-test-1" in t for t in [*kept, self.out]))

    def test_missing_key_is_explained(self):
        code, got = self.go([], [], mode="medium", key="")
        self.assertEqual((code, got["status"]), (1, "failed"))
        self.assertIn("TEST_KEY", self.out)

    def test_bad_calls_do_not_end_the_job(self):
        broken = call("read")
        broken["tool_calls"][0]["function"]["arguments"] = "{not json"
        code, _ = self.go([broken, call("read", path="nope"), call("edit", path="a.txt", old="zzz", new=""),
                           call("shell", cmd="ls"), finish(), finish()])
        self.assertEqual(code, 0, self.out)
        r = self.results()
        self.assertIn("not valid JSON", r[0])
        for m in self.seen["light"][-1]["body"]["messages"]:
            for c in m.get("tool_calls") or []:
                json.loads(c["function"]["arguments"])              # a server refuses broken ones
        self.assertIn("no file nope", r[1])
        self.assertIn("0 times", r[2])
        self.assertIn("NOT DONE", r[3])

    def test_wrong_types_are_survived(self):
        odd = call("finish", status="done", answer='{"n": 3}', message=7)
        code, got = self.go([call("read", path=5), call("harness", args=3), odd, odd])
        self.assertEqual((code, got["answer"]), (0, {"n": 3}), self.out)

    def test_approval_must_name_the_step(self):
        code, got = self.go([finish("needs_approval"), finish("needs_approval", action="a", target="b")])
        self.assertEqual((code, got["approval"]["target"]), (3, "b"), self.out)

    def test_an_edit_that_changes_nothing_is_refused(self):
        self.go([call("edit", path="a.txt", old="one", new="one"), finish("failed")])
        self.assertIn("the same", self.results()[0])

    def test_a_stuck_model_is_stopped(self):
        code, got = self.go([call("read", path="a.txt")] * 20)
        self.assertEqual((code, got["status"]), (1, "failed"))

    def test_every_format_does_the_same_job(self):
        script = [call("read", path="a.txt"), {"role": "assistant", "content": "thinking aloud"},
                  call("edit", path="a.txt", old="one", new="two"), *[finish(answer={"n": 2})] * 2]
        for api, path, talk in (("chat", "/chat/completions", "messages"), ("responses", "/responses", "input"),
                                ("anthropic", "/messages", "messages")):
            with self.subTest(api):
                (self.job / "a.txt").write_text("one\n")
                code, got = self.go([], script, mode="medium", api=api)
                self.assertEqual((code, got["status"], got["answer"]), (0, "done", {"n": 2}), self.out)
                self.assertEqual((self.job / "a.txt").read_text(), "two\n")
                self.assertEqual(got["usage"], {"calls": 5, "tokens_in": 50, "tokens_out": 5})
                self.assertEqual(self.seen["medium"][0]["path"], "/medium" + path)
                for before, after in zip(self.seen["medium"], self.seen["medium"][1:]):     # history is only added to
                    self.assertEqual(after["body"][talk][:len(before["body"][talk])], before["body"][talk])
                last = json.dumps(self.seen["medium"][-1]["body"][talk])
                if api != "chat":
                    for n in range(1, 5):
                        self.assertIn(f'"s{n}"', last)
                if api == "responses":
                    b = self.seen["medium"][-1]["body"]
                    self.assertIs(b["store"], False)
                    self.assertEqual({t["type"] for t in b["tools"]}, {"function"})
                    self.assertEqual([i["call_id"] for i in b["input"] if i.get("type") == "function_call_output"], ["c1", "c3", "c4"])
                if api == "anthropic":
                    b = self.seen["medium"][-1]["body"]
                    self.assertEqual([m["role"] for m in b["messages"]], ["user", "assistant"] * 4 + ["user"])
                    self.assertEqual(b["messages"][2]["content"][0]["tool_use_id"], "c1")
                    self.assertIn("input_schema", b["tools"][0])
                    sent = {k.lower(): v for k, v in self.seen["medium"][0]["headers"].items()}
                    self.assertEqual(sent["x-api-key"], "sk-test-1")
                    self.assertIn("anthropic-version", sent)
                    self.assertNotIn("authorization", sent)

    def test_a_provider_with_its_own_address_and_headers(self):
        more = ('url = "BASE/medium/deployments/x?api-version=1"\nkey_header = "api-key: {key}"\n'
                '[medium.headers]\nX-Team = "a \\"b\\""\n[medium.extra]\nreasoning_effort = "low"')
        code, got = self.go([], [finish()] * 2, mode="medium", more=more)
        one = self.seen["medium"][0]
        sent = {k.lower(): v for k, v in one["headers"].items()}
        self.assertEqual((code, one["path"]), (0, "/medium/deployments/x?api-version=1"), self.out)
        self.assertEqual((sent["api-key"], sent["x-team"], one["auth"]), ("sk-test-1", 'a "b"', None))
        self.assertEqual(one["body"]["reasoning_effort"], "low")

    def test_settings_that_cannot_work_are_explained(self):
        for more, why in (('url = "http://example.com/v1"', "unencrypted"), ('key_header = "api-key"', "{key}")):
            code, got = self.go([], [], mode="medium", more=more)
            self.assertIn(why, got["message"])
            self.assertEqual(self.seen["medium"], [])
        self.assertIn("chat, responses or anthropic", self.go([], [], mode="medium", api="soap")[1]["message"])

    def test_provider_errors_and_refusals_are_reported(self):
        _, got = self.go([], [{"raw": {"error": {"message": "no such model"}}}], mode="medium", status=404)
        self.assertIn("404: no such model", got["message"])
        self.assertNotIn("sk-test-1", json.dumps(got) + self.out)
        _, got = self.go([], [{"raw": {"content": [], "stop_reason": "refusal", "stop_details": {"explanation": "not that"}}}],
                         mode="medium", api="anthropic")
        self.assertIn("not that", got["message"])

    def test_a_call_cut_off_by_the_length_limit_is_not_run(self):
        half = {"raw": {"stop_reason": "max_tokens", "content": [{"type": "tool_use", "id": "h", "name": "write",
                                                                "input": {"path": "half.txt", "content": "ha"}}]}}
        self.go([], [half, finish("failed")], mode="medium", api="anthropic")
        self.assertFalse((self.job / "half.txt").exists())

    def test_line_ends_are_kept(self):
        (self.job / "w.txt").write_bytes(b"one\r\ntwo\r\n")
        self.go([call("edit", path="w.txt", old="one\ntwo", new="1\n2"), finish("failed")])
        self.assertEqual((self.job / "w.txt").read_bytes(), b"1\r\n2\r\n")


if __name__ == "__main__":
    unittest.main()
