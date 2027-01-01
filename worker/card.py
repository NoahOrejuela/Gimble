"""Harness cards: what a harness is, how it is run and where its settings are, learned from the harness itself.

Nothing here knows any particular harness. A card comes from the README, the command's own --help, and the names of the
files that look like settings, docs or plugins. It is kept until the harness's files change.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SKIP = {".git", "__pycache__", "node_modules", ".venv", "brand", "tests", "test", ".github"}
SETTINGS = {".toml", ".yaml", ".yml", ".ini", ".json", ".env"}


def files(root: Path, most=4000):
    """Every file worth knowing about, as sorted relative paths."""
    out = []
    for folder, subs, names in os.walk(root):
        subs[:] = sorted(s for s in subs if s not in SKIP)
        for name in sorted(names):
            out.append((Path(folder) / name).relative_to(root))
            if len(out) >= most:
                return out
    return out


def version(root: Path) -> str:
    """Changes when any file does. Sizes and times are enough; reading everything would be slow."""
    h = hashlib.sha256()
    for f in files(root):
        s = (root / f).stat()
        h.update(f"{f} {s.st_size} {s.st_mtime_ns}\n".encode())
    return h.hexdigest()[:16]


def module_of(root: Path) -> str:
    """The package that `python -m` can run."""
    found = [p.parent.name for p in sorted(root.glob("*/__main__.py")) if p.parent.name not in SKIP]
    if not found:
        raise ValueError(f"{root} has no Python package with a __main__.py, the only kind of harness Gimble can run yet")
    names = re.sub(r"[^a-z0-9]", "", root.name.lower())
    return next((m for m in found if m.lower() in names), found[0])


def readme(text: str) -> str:
    """The README without badges, pictures, HTML and setup for other programs."""
    text = re.sub(r"<!--.*?-->|<picture>.*?</picture>|<details>.*?</details>|```mermaid.*?```", "", text, flags=re.S)
    text = re.sub(r"</?[a-z][^>\n]*>", "", text)
    keep, skipping = [], False
    for line in text.splitlines():
        if line.startswith("#"):
            skipping = bool(re.search(r"contribut|licen[cs]e|writeup|results|hardware|platform support", line, re.I))
        if not skipping and not re.match(r"\s*(\[?!\[|---+\s*$)", line):
            keep.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip()


def help_text(root: Path, module: str, *args) -> str:
    env = {**os.environ, "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "COLUMNS": "110"}
    try:
        done = subprocess.run([sys.executable, "-m", module, *args, "--help"], env=env, capture_output=True, text=True,
                              timeout=30, stdin=subprocess.DEVNULL)
        return (done.stdout or done.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"(no help: {e})"


def build(root: Path) -> dict:
    module, every = module_of(root), files(root)
    top = next((root / f for f in every if str(f).lower() == "readme.md"), None)
    text = readme(top.read_text(encoding="utf-8", errors="replace")) if top else ""
    return {
        "name": module, "version": version(root), "source": str(root),
        "run": f"python3 -m {module}",
        "readme": text[:5000] + ("\n(cut short: read HARNESS/README.md for the rest)" if len(text) > 5000 else ""),
        "help": help_text(root, module)[:3500],
        "docs": [str(f) for f in every if f.suffix == ".md" and f.parts[0] == "docs"][:30],
        "settings": [str(f) for f in every if f.suffix in SETTINGS and len(f.parts) <= 2][:20],
        "plugins": [str(f) for f in every if "plugin" in f.parts[0].lower() and f.suffix == ".py"][:20],
        "code": [str(f) for f in every if f.suffix == ".py" and f.parts[0] == module and len(f.parts) == 2][:50],
    }


def card(root: Path, cache: Path) -> dict:
    """The kept card if the harness is unchanged, else a new one."""
    root = root.resolve()
    kept = cache / f"{root.name}-{hashlib.sha256(str(root).encode()).hexdigest()[:8]}.json"
    try:
        old = json.loads(kept.read_text(encoding="utf-8"))
        if old["version"] == version(root):
            return old
    except (OSError, ValueError, KeyError):
        pass
    new = build(root)
    cache.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps(new, indent=1), encoding="utf-8")
    return new


def show(c: dict) -> str:
    """The card as the model reads it."""
    lists = "\n".join(f"{label}: {', '.join('HARNESS/' + f for f in c[key])}" for label, key in
                      (("Docs", "docs"), ("Settings and examples", "settings"), ("Example plugins", "plugins"),
                       ("Code", "code")) if c[key])
    return (f"THE HARNESS: {c['name']}, run as `{c['run']}`\n{lists}\n\n"
            f"ITS HELP\n{c['help']}\n\nITS README\n{c['readme']}")
