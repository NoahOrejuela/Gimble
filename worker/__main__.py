"""python3 -m worker --job FOLDER --state FOLDER --harness FOLDER

Reads one JSON request per line, {"tool": ..., "args": {...}}, and answers each with {"ok": ..., "text": ...}.
Whether a request is allowed is decided by the core before it gets here.
"""
import argparse
import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import card as cards

MOST = 6000            # characters of any one answer
TEXT = "utf-8"


class Trouble(Exception):
    """Something the model should read and act on."""


def cut(text: str, hint="") -> str:
    return text if len(text) <= MOST else text[:MOST] + f"\n(cut short at {MOST} characters{hint})"


def load(path: Path) -> tuple[str, str]:
    """A file's text with plain line ends, and the line end it uses."""
    text = path.read_bytes().decode(TEXT)
    return text.replace("\r\n", "\n"), "\r\n" if "\r\n" in text else "\n"


def store(path: Path, text: str, end="\n"):
    path.write_bytes(text.replace("\n", end).encode(TEXT))


def split(command: str) -> list[str]:
    """Shell words. On Windows a backslash is part of a path."""
    if os.name != "nt":
        return shlex.split(command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=False)
    lexer.whitespace_split, lexer.escape, lexer.commenters = True, "", ""
    return [*lexer]


class Worker:
    def __init__(self, job: Path, state: Path, harness: Path):
        self.job, self.state, self.harness = job.resolve(), state.resolve(), harness.resolve()
        self.card = cards.card(self.harness, self.state.parent / "cards")
        self.saved: dict[Path, Path | None] = {}        # file -> its copy, or None if it was not there

    # ---- paths and copies ------------------------------------------------------------------------------------------
    def find(self, path: str) -> Path:
        """A path in the job folder, or in the harness's source if it starts with HARNESS/."""
        if path == "HARNESS" or path.startswith("HARNESS/"):
            return self.harness / path[8:]
        p = Path(path).expanduser()
        return p if p.is_absolute() else self.job / p

    def keep(self, path: Path):
        if path in self.saved:
            return
        copy = None
        if path.exists():
            copy = self.state / "before" / str(len(self.saved))
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, copy)
        self.saved[path] = copy
        (self.state / "undo.json").write_text(json.dumps(
            {str(k): str(v) if v else None for k, v in self.saved.items()}, indent=1), encoding=TEXT)

    def undo(self) -> str:
        """Put back every file this job edited. Files the harness itself wrote stay."""
        for path, copy in self.saved.items():
            if copy:
                shutil.copy2(copy, path)
            else:
                path.unlink(missing_ok=True)
        n = len(self.saved)
        self.saved.clear()
        return f"put back {n} file(s)"

    def changes(self) -> str:
        """What this job's edits come to, as a diff."""
        out = []
        for path, copy in self.saved.items():
            was = copy.read_text(encoding=TEXT, errors="replace").splitlines() if copy else []
            now = path.read_text(encoding=TEXT, errors="replace").splitlines() if path.exists() else []
            out += difflib.unified_diff(was, now, f"{path.name} before", f"{path.name} now", lineterm="", n=1)
        return cut("\n".join(out) or "(no file was changed)")

    # ---- tools -----------------------------------------------------------------------------------------------------
    def list(self, path=".") -> str:
        p = self.find(path)
        if not p.is_dir():
            raise Trouble(f"{path} is not a folder")
        rows = [f"{c.name}/" if c.is_dir() else f"{c.name}  {c.stat().st_size} bytes" for c in sorted(p.iterdir())
                if c.name not in ("__pycache__", ".git")]
        return cut("\n".join(rows) or "(empty)")

    def read(self, path, start=1) -> str:
        p = self.find(path)
        try:
            lines = p.read_text(encoding=TEXT).splitlines()
        except FileNotFoundError:
            there = f". There is a HARNESS/{path}" if (self.harness / path).is_file() else ""
            raise Trouble(f"there is no file {path} in the job folder{there}") from None
        except IsADirectoryError:
            raise Trouble(f"{path} is a folder; use list") from None
        except (OSError, UnicodeDecodeError):
            raise Trouble(f"{path} is not a text file") from None
        start, out, size = max(1, int(start)), [], 0
        for n, line in enumerate(lines[start - 1:], start):
            size += len(line) + 1
            if size > MOST and out:
                return "\n".join(out) + f"\n(more: read it again with start={n}; the file has {len(lines)} lines)"
            out.append(line[:MOST])
        return "\n".join(out) or "(empty)"

    def search(self, pattern, path=".") -> str:
        try:
            rx = re.compile(pattern, re.I)
        except re.error:
            rx = re.compile(re.escape(pattern), re.I)
        p, hits = self.find(path), []
        for f in [p] if p.is_file() else [p / x for x in cards.files(p)]:
            try:
                for n, line in enumerate(f.read_text(encoding=TEXT).splitlines(), 1):
                    if rx.search(line):
                        hits.append(f"{f.relative_to(p) if f != p else f.name}:{n}: {line.strip()[:220]}")
            except (OSError, UnicodeDecodeError):
                continue
            if len(hits) > 60:
                break
        return cut("\n".join(hits[:60]) or "no match")

    def edit(self, path, old, new) -> str:
        p = self.find(path)
        text, end = load(p) if p.is_file() else (None, "")
        if text is None:
            raise Trouble(f"there is no file {path}; use write to make one")
        if old == new:
            raise Trouble("`old` and `new` are the same, so nothing would change")
        if not old or text.count(old) != 1:
            raise Trouble(f"`old` is in {path} {text.count(old) if old else 0} times; it must be there exactly once. "
                          "Copy it from the file, with more of the lines around it if needed.")
        self.keep(p)
        store(p, text.replace(old, new), end)
        return f"changed {path}"

    def write(self, path, content) -> str:
        p = self.find(path)
        self.keep(p)
        p.parent.mkdir(parents=True, exist_ok=True)
        store(p, content)
        return f"wrote {path} ({len(content)} characters)"

    def harness_run(self, args, stdin="") -> str:
        args = split(args) if isinstance(args, str) else [str(a) for a in args]
        while args and (args[0] in ("python", "python3", "-m", self.card["name"]) or args[0].endswith("/python3")):
            args.pop(0)                                 # models often repeat the whole command
        env = {**os.environ, "PYTHONPATH": str(self.harness), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "TERM": "dumb",
               "COLUMNS": "110"}
        try:
            done = subprocess.run([sys.executable, "-m", self.card["name"], *args], cwd=self.job, env=env, timeout=120,
                                  input=stdin if not stdin or stdin.endswith("\n") else stdin + "\n",
                                  capture_output=True, encoding=TEXT, errors="replace")
        except subprocess.TimeoutExpired:
            raise Trouble("it was still running after 120 s, so it was stopped. If it is a service, look for a command "
                          "that starts it in the background.") from None
        out = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", done.stdout + done.stderr).strip()
        if len(out) > MOST:
            out = out[:MOST // 2] + "\n(middle left out)\n" + out[-MOST // 2:]
        return f"exit code {done.returncode}\n{out}"

    def request(self, url, user_agent="gimble") -> str:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": user_agent}), timeout=20) as r:
                return cut(f"status {r.status}\n" + r.read(MOST * 2).decode(TEXT, "replace"))
        except urllib.error.HTTPError as e:
            return cut(f"status {e.code}\n" + e.read(MOST).decode(TEXT, "replace"))

    TOOLS = {"list": list, "read": read, "search": search, "edit": edit, "write": write, "harness": harness_run,
             "request": request}

    def answer(self, ask: dict) -> dict:
        tool, args = ask.get("tool"), ask.get("args") or {}
        try:
            if tool == "card":
                return {"ok": True, "text": cards.show(self.card), "job": self.list()}
            if tool == "changes":
                return {"ok": True, "text": self.changes()}
            if tool == "undo":
                return {"ok": True, "text": self.undo()}
            return {"ok": True, "text": self.TOOLS[tool](self, **args)}
        except KeyError:
            return {"ok": False, "text": f"there is no tool {tool}"}
        except Exception as e:                          # one bad call must not end the job
            return {"ok": False, "text": f"error: {e}"}


def main():
    p = argparse.ArgumentParser(prog="worker")
    for name in ("job", "state", "harness"):
        p.add_argument(f"--{name}", type=Path, required=True)
    a = p.parse_args()
    a.state.mkdir(parents=True, exist_ok=True)
    try:
        worker = Worker(a.job, a.state, a.harness)
    except Exception as e:
        print(json.dumps({"ok": False, "text": f"cannot learn this harness: {e}"}), flush=True)
        return 1
    print(json.dumps({"ok": True, "text": "ready"}), flush=True)
    for line in sys.stdin:
        print(json.dumps(worker.answer(json.loads(line))), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
