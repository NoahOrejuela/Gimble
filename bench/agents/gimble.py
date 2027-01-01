"""Runs gimble on one benchmark task: python3 -m bench run --agent "python3 /path/to/gimble/bench/agents/gimble.py light"

The part of TASK.md after the line of dashes is about answer.json, which gimble writes by itself.
"""
import os
import subprocess
import sys
from pathlib import Path

task = Path("TASK.md")
wish = task.read_text(encoding="utf-8").split("\n---\n")[0]
task.unlink()
gimble = Path(__file__).resolve().parents[2] / "build" / ("gimble.exe" if os.name == "nt" else "gimble")
mode = sys.argv[1] if len(sys.argv) > 1 else "light"
sys.exit(subprocess.run([gimble, "--mode", mode, "--harness", os.environ["HARNESS_DIR"], "--answer", "answer.json", "-"],
                        input=wish, encoding="utf-8").returncode)
