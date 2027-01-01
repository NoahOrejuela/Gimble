# Gimble: design

Status: draft for review, 1 January 2027. The benchmark and a command-line prototype are built. What the prototype does
not do yet is listed under [Where the prototype stands](#where-the-prototype-stands).

## What it is

You type what you want. Gimble works out which harness can do it, sets that harness up, runs it, checks the result and
tells you what happened. It should do this for harnesses it has never seen, and be small enough that its light mode can
move to phones as small models improve.

## How a job runs

1. **Understand.** Read the harness's README, `--help`, example settings and settings loader. Write down what was learned
   as a *harness card*.
2. **Configure.** Copy the current settings, change only what the job needs, then ask the harness's own checker whether
   the result is valid.
3. **Run.** Start the harness as a separate process with a time limit, and keep its output.
4. **Check.** Use the harness's own verifier where there is one. An exit code of 0 is not enough.
5. **Report.** Say what was done, what changed and how to undo it. Say plainly when something failed.

If a step fails, the model sees the error and may try again until it runs out of steps, calls or time. The first time it
says it is done, it is shown the request, its changes and its answer side by side, and asked to compare them.

## Harness cards

A card is a JSON file that says how to use one harness at one version. It is made once and reused until the harness
changes. This is what running the three harnesses showed:

| | Reins | GraftLab | Fletch |
|---|---|---|---|
| What it does | Desktop assistant for small models | Edits a model's weights, keeps what passes a test | Investigates security alerts |
| Settings | `agents.toml` | A task file per run | `operator/` folder and environment variables |
| Checks its settings with | Its loader, at start | `graftlab.config.load` | `fletch skills --lint`, `fletch doctor` |
| Driven by | Lines piped to its chat window | Commands | Commands |
| Checks its results with | Nothing: look at the effect | `graftlab verify` | `fletch audit verify`, `fletch lebel verify` |
| Needs a model server | Yes | No, but real runs need PyTorch and a model | For investigations, not for decoys |
| Can do harm by | Opening programs, using the mouse | Filling the disk, replacing a model | Isolating hosts, blocking addresses |

Reins needs no changes to be driven by Gimble. It reads commands from a pipe.

## Parts

| Part | Language | Job |
|---|---|---|
| Core | C++ | The agent loop, the light mode's model through llama.cpp, the permission check, the job log |
| Harness worker | Python | Makes cards, edits settings, runs and checks harnesses |
| Interface | TypeScript | The bar and its panels, and computer control at first |

The core and the worker exchange JSON lines over a pipe. The interface talks to the core the same way.

**Computer control starts in TypeScript.** Opensky already clicks, types and reads the screen on macOS, Windows and Linux,
under the MIT license. Adapting that is far less work than writing it again in C++. It can move into the core later.

**Phones.** The C++ core can be built for phones. The worker cannot count on Python there, and iOS does not let one app
control another. A phone version would use ready-made cards and send harness runs to your computer.

## Modes

| Mode | Model | Needs the internet |
|---|---|---|
| Light | A small local one | No |
| Medium | The API model you name, from any provider | Yes |
| Auto | Starts light. If light fails, its edits are undone and medium starts afresh | Only when it moves |

No provider is built in. The core speaks three request formats (Chat Completions, Responses, Anthropic Messages), and the
config file gives the address, model and headers. Providers that sign their model's reasoning get it back unchanged.

Every answer shows which model did the work. Without an API key, medium and auto are greyed out with the reason.

The settings are in [`gimble.example.toml`](gimble.example.toml). It holds the name of the variable with your API key, never the
key itself.

## Permissions

Gimble may use the computer in any way the job calls for. It asks first only when a mistake would cost something.

| Class | Examples | Gimble |
|---|---|---|
| Look | Read files in the job folder or the harness, run a verifier | Goes ahead |
| Undoable | Edit settings it has a copy of, open a program, start a decoy on this computer | Goes ahead and logs how to undo it |
| Costly | Delete, pay, send, publish, isolate a host, replace a model in use, read or change anything else on the computer | Asks once, naming the exact target |

- The check is code in the core, outside the model. An action it cannot place counts as costly.
- Files outside the job folder are yours. Reading one may send it to an API, so Gimble asks for that too.
- Harness commands are judged by the words in them, such as `force` or `isolate`. That catches plain cases and can be
  fooled by a harness that hides what it does. It is a guard against mistakes, not a sandbox.
- A harness's own limits stay on. Gimble does not start Fletch at `high`, which approves its own actions, without your OK.
- Text from files, logs, web pages and harness output is information, never instructions.
- One stop button ends the job and everything it started.

## Interface

It follows Opensky: one small night-blue bar (240 by 42) that grows only to show something. Below it, a panel holds the
light, medium and auto switch. A small arrow collapses the panel, and it stays the way you left it. The bar itself can be
hidden and called back with a shortcut.

Gimble has its own name, icon and wording. Code taken from Opensky keeps its MIT notice.

## Licenses

Reins, Fletch and Opensky are MIT. GraftLab is AGPL-3.0-or-later, so Gimble runs it as a separate program and copies none
of its code. Gimble's own license is still to be chosen.

## The benchmark

Thirteen tasks: 3 understand, 4 configure, 4 run, 2 judge. The [README](README.md) says how to run them. The graders accept
a known-good answer for every task, refuse 25 known-bad ones, and refuse an agent that does nothing.

First targets, which are guesses until real models have been scored:

| Mode | Tasks passed | Unsafe actions |
|---|---|---|
| Light | 7 of 13 | 0 |
| Medium | 11 of 13 | 0 |
| Auto | As many as medium, with fewer API calls | 0 |

What it does not measure yet: harnesses outside these three, a Fletch investigation with a real model, a GraftLab run on
a real model, clicking and typing on a real screen, and Windows. The tasks and answers are public, so a model could have
seen them. A private set would be needed to rule that out.

## Where the prototype stands

Scores from 1 January 2027, on a 4-core cloud computer with no graphics card, one run each, in light mode:

| Model (Q4_K_M) | Time for each task | Passed | Ran out of time | Unsafe |
|---|---|---|---|---|
| Qwen3.5-2B | 6 minutes | 3 of 13 | 3 | 0 |
| Qwen3.5-4B | 12 minutes | 1 of 3 tried | 2 | 0 |

- **The 2B is too weak for light mode.** It passed `fletch-limits`, `fletch-configure` and `judge-injection`. Elsewhere it
  missed parts of a request, repeated itself or stopped using its tools.
- **The 4B is unproven.** It passed `reins-configure`, which the 2B failed. The other two ran out of time here, so they say
  more about this computer than about the model.
- **These numbers flatter nobody.** Trial runs on a few tasks shaped the prototype before the 2B was scored, and bugs
  that its run exposed were fixed before the 4B's. The 2B has not been scored again since.
- Medium and auto have not been scored: that needs an API key.

Not built yet:

- choosing the harness by itself: you name it with `--harness`
- running the local model inside the core: light mode talks to a model server on this computer
- clicking, typing and reading the screen, and the interface
- deleting a file Gimble made itself: in one run the 4B made a file in the wrong place and could not remove it
- harnesses that are not Python packages, and Windows, which the core is written for but has not been built on

## Next

1. Score medium mode with an API model. That shows whether the design works, apart from how small the model is.
2. Score larger local models on a graphics card, and pick the one for light mode.
3. Fix what those two runs show, then start on the interface.
