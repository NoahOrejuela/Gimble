# Gimble

An agent that learns how a harness works, sets it up and runs it for you.

Gimble is an early prototype. It runs from the command line, one job at a time, and you name the harness. There is no
window yet. The [design](SPEC.md) says where it is going and how it scores so far.

## Try it

You need CMake, a C++17 compiler, Python 3.12 or newer and curl. Each push is
built and tested on Linux, Windows and macOS. On Windows, run the commands in Git Bash, with `python` for `python3`.

```bash
cmake -B build && cmake --build build
cp gimble.example.toml gimble.toml      # then set the model server
llama-server -m MODEL.gguf --jinja -c 24576 --port 8080      # or Ollama, LM Studio, ...
```

Medium mode uses whichever API you name in `gimble.toml`. No provider is built in. Gimble speaks three formats: OpenAI's
Chat Completions, which most providers also accept, OpenAI's Responses, and Anthropic's Messages. Address, key header and
other headers can be set too. The formats are tested against stand-in servers, not yet against the real providers.

Then, in the folder that holds the work:

```bash
export GIMBLE_CONFIG=/path/to/gimble/gimble.toml
/path/to/gimble/build/gimble --harness /path/to/a/harness "what you want"
```

- It changes files only in the folder you run it in. It keeps a copy of each one first, in `~/.gimble`, next to a log of
  every step.
- It asks before a step that is costly or that it cannot place. With nobody at the keyboard, that is a no.
- **This is not a sandbox.** A harness that Gimble starts has your permissions, and can do whatever it does when you run it.
- It can run harnesses that are Python packages with a `__main__.py`.

Tests: `build/test_policy` and `python3 -m unittest core/tests/test_loop.py`. Neither needs a model.

## The benchmark

Thirteen tasks on three harnesses, pinned to exact commits: [Reins](https://github.com/NoahOrejuela/Reins-Harness),
[GraftLab](https://github.com/NoahOrejuela/GraftLab) and [Fletch](https://github.com/NoahOrejuela/Fletch). You need
Python 3.12 or newer and git. There is nothing to install.

```bash
python3 -m bench fetch                                # clone the harnesses at their pinned commits
python3 -m bench list                                 # the tasks
python3 -m bench run --agent "COMMAND" --out results  # grade an agent
python3 -m unittest bench.tests.test_graders          # test the graders themselves
```

To grade Gimble itself, use `--agent "python3 $PWD/bench/agents/gimble.py light"`.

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

## Other people's code

`core/vendor` holds [nlohmann/json](https://github.com/nlohmann/json) 3.12.0 (MIT), [toml++](https://github.com/marzer/tomlplusplus)
3.4.0 (MIT) and [subprocess.h](https://github.com/sheredom/subprocess.h) (public domain), each with its license in the file.
