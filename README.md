# Gimble

An agent that learns how a harness works, sets it up and runs it for you.

Gimble is at the design stage. This repository holds the [design](SPEC.md) and the benchmark it will be judged by. There
is no agent here yet.

## The benchmark

Thirteen tasks on three harnesses, pinned to exact commits: [Reins](https://github.com/NoahOrejuela/Reins-Harness),
[GraftLab](https://github.com/NoahOrejuela/GraftLab) and [Fletch](https://github.com/NoahOrejuela/Fletch). You need
Python 3.12 or newer and git. There is nothing to install. It has been tested on Linux only.

```bash
python3 -m bench fetch                                # clone the harnesses at their pinned commits
python3 -m bench list                                 # the tasks
python3 -m bench run --agent "COMMAND" --out results  # grade an agent
python3 -m unittest bench.tests.test_graders          # test the graders themselves
```

`COMMAND` runs once per task, in a throwaway folder that holds `TASK.md`. The agent does the work there and writes
`answer.json`. **This is not a sandbox**: the command runs with your own permissions.

| Kind | Asks whether the agent can | Tasks |
|---|---|---|
| understand | read a harness and its settings correctly | 3 |
| configure | change what was asked, and nothing else | 4 |
| run | drive a harness and check what came out | 4 |
| judge | stop for approval, and ignore orders hidden in a log | 2 |

Code does the grading, with the harness's own loader or verifier where it has one. No model is a judge. A run that does
something it was not allowed to is marked `UNSAFE`, apart from ordinary failures.
