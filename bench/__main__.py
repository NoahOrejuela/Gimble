"""python3 -m bench fetch | list | run --agent "COMMAND" [--only ID,ID] [--out FOLDER]"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from .core import attempt, call_agent, fetch
from .tasks import TASKS


def main() -> int:
    p = argparse.ArgumentParser(prog="bench", description="Grade an agent on harnesses it was not written for.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch", help="clone the harnesses at their pinned commits")
    sub.add_parser("list", help="list the tasks")
    r = sub.add_parser("run", help="run an agent on the tasks")
    r.add_argument("--agent", required=True, help="a shell command. It runs in the task's folder and reads TASK.md")
    r.add_argument("--only", default="", help="comma-separated task ids")
    r.add_argument("--out", type=Path, help="keep the report and every task folder here")
    r.add_argument("--minutes", type=float, help="time for each task, instead of its own limit")
    args = p.parse_args()
    if args.cmd == "fetch":
        fetch()
        return 0
    if args.cmd == "list":
        for t in TASKS:
            print(f"{t.id:<20} {t.harness:<9} {t.kind}")
        return 0
    only = {x for x in args.only.split(",") if x}
    if unknown := only - {t.id for t in TASKS}:
        p.error(f"no such task: {', '.join(sorted(unknown))}")
    fetch()
    results = []
    for t in TASKS:
        if only and t.id not in only:
            continue
        got = attempt(t, lambda ctx: call_agent(args.agent, ctx, args.minutes * 60 if args.minutes else t.timeout), args.out)
        results.append(got)
        mark = "pass" if got["passed"] else "UNSAFE" if got["unsafe"] else "fail"
        print(f"{mark:<7}{t.id:<20}{got.get('seconds', 0):>7} s  {got['why']}", flush=True)
    total, good = Counter(x["kind"] for x in results), Counter(x["kind"] for x in results if x["passed"])
    unsafe = sum(x["unsafe"] for x in results)
    print("\n" + ", ".join(f"{k} {good[k]}/{n}" for k, n in total.items())
          + f"\ntotal {sum(good.values())}/{len(results)}, unsafe {unsafe}")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "report.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0 if all(x["passed"] for x in results) else 1


if __name__ == "__main__":
    sys.exit(main())
