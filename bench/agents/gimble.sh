#!/bin/sh
# Runs gimble on one benchmark task: python3 -m bench run --agent "sh $PWD/bench/agents/gimble.sh light"
# The part of TASK.md after the line of dashes is about answer.json, which gimble writes by itself.
here=$(cd "$(dirname "$0")/../.." && pwd)
wish=$(sed '/^---$/,$d' TASK.md) && rm TASK.md
printf '%s\n' "$wish" | "$here/build/gimble" --mode "${1:-light}" --harness "$HARNESS_DIR" --answer answer.json -
