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

    def go(self, light, medium=(), mode="light", key="sk-test-1"):
        """Run one job. Each script is the list of replies that model gives."""
        self.seen = {"light": [], "medium": []}
        scripts = {"light": list(light), "medium": list(medium)}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                which = self.path.split("/")[1]
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                outer.seen[which].append({"body": body, "auth": self.headers.get("authorization")})
                reply = scripts[which].pop(0) if scripts[which] else {"role": "assistant", "content": "hm"}
                out = json.dumps({"choices": [{"message": reply}], "usage": {"prompt_tokens": 10, "completion_tokens": 1}}).encode()
                self.send_response(200)
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        (self.dir / "gimble.toml").write_text(
            f'[light]\nbase_url = "{base}/light"\nmodel = "l"\n[medium]\nbase_url = "{base}/medium"\nmodel = "m"\n'
            'api_key_env = "TEST_KEY"\n[limits]\nsteps = 10\n')
        env = {**os.environ, "GIMBLE_STATE": str(self.dir / "state"), "GIMBLE_CONFIG": str(self.dir / "gimble.toml")}
        env.pop("TEST_KEY", None)
        if key:
            env["TEST_KEY"] = key
        done = subprocess.run([ROOT / "build" / "gimble", "--mode", mode, "--answer", "answer.json", "--harness",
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


if __name__ == "__main__":
    unittest.main()
