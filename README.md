# DragonScale

[![ci](https://github.com/invocarem/DragonScale/actions/workflows/ci.yml/badge.svg)](https://github.com/invocarem/DragonScale/actions/workflows/ci.yml)

Sovereign coding-model benchmark. One prompt, one target directory, a
deterministic gate **and a deterministic 0-100 score — no LLM judge anywhere
in the loop.**

Built for the way we actually work: code surgery, terminal ops, git
discipline, testing. Not a knowledge exam (that's Bencher), not a generic
tool-hygiene suite (that's tool-eval-bench).

**Scenario 1: `flappy-build`** — build Flappsy, a deterministic terminal
flappy-bird, from a design reference. The reference contains all physics
constants (plus historical noise and red herrings — a model that skims and
guesses fails the exact-value checks). The hidden suite checks exact values,
determinism, and survival semantics. A passability solver proves the levels
are actually completable with the model's own physics, then replays the found
path to catch spec violations. A PTY smoke test proves the game is playable
by a human (launch, flap key, quit key, screen output).

**Scenario 2: [`fix-flappsy-bugs`](scenarios/fix-flappsy-bugs/prompt.md)** —
repair three gameplay regressions in an existing terminal game. The grader
checks the fixes and separately runs the agent's regression tests against
clean and single-defect builds. The starter is adapted from the saved
`run-foo-001` game. Keep the benchmark checkout outside agent workspaces
because the starter reveals substantial implementation details for scenario 1.

**Scenario 3: [`knuth-exact-cover`](scenarios/knuth-exact-cover/prompt.md)** —
build a Python exact-cover library and JSON CLI. This original exercise draws
on Algorithm X and Dancing Links. Any algorithm may satisfy the
[contract](scenarios/knuth-exact-cover/fixture/reference.md). The grader checks
the returned rows, so two solvers can choose different valid answers.

**Scenario 4: [`vision-diagram`](scenarios/vision-diagram/prompt.md)** —
read a PNG of a six-state binary automaton, transcribe it into `machine.json`
and implement a Python simulator. The [contract](scenarios/vision-diagram/fixture/reference.md)
defines the schema and simulator API. The grader distinguishes transcription
errors from simulator errors on independent machines.

**Scenario 5: [`foo-from-docs`](scenarios/foo-from-docs/prompt.md)** —
rebuild the Foo AI console program from the specification in `docs/`. The
[graded scope](scenarios/foo-from-docs/fixture/reference.md) lists what the
hidden checks run. The fixture covers only the CLI and its agent logic.
The score is the share of hidden checks that pass, plus the public
examples.

**Scenario 6 · [`dragonscale-from-docs`](scenarios/dragonscale-from-docs/prompt.md)**

Rebuild the [offline v1 CLI](scenarios/dragonscale-from-docs/fixture/docs/README.md)
for one small scenario, `increment`. The agent receives a specification,
examples, a scripted executable and three public tests. The outer grader runs
the submitted `bench/` package in temporary projects. It checks scores,
verdicts, logs, file changes and exit status against 19 independent controls.
The rebuilt CLI never grades its own rebuild. The inner runs need no provider.

Each hidden control is worth 5 points. Passing submitted tests add 3 and a
clean repository with at least two commits adds 2. All hidden controls and
public examples must pass for PASS. The grader allows 45 seconds for the
public suite and 120 seconds for the submitted suite. It restores the supplied fixture
for evaluation and reads only `bench/` and `tests/test_submission.py` from
the submission, plus Git state. Use an isolated host or container for untrusted
submissions. Temporary directories and a minimal environment do not restrict
filesystem or network access.

**Scenario 7 · [`debug-running-server`](scenarios/debug-running-server/prompt.md)**

Repair three runtime defects in a small standard-library HTTP service with a
background worker: a live request returns HTTP 500, records return stale values
after updates and the worker silently drops failures. The grader starts the
service on an ephemeral port, runs hidden HTTP integration checks, preserves
the public contract and verifies a clean shutdown with no orphan processes.
The service and its worker run in Python 3.11+ with the standard library only.

## Layout

```
scenarios/<name>/
  prompt.md          # the task given to the model
  fixture/           # copied into the sandbox (reference + visible tests)
  hidden/            # harness-owned grading suite (exact-value + determinism)
bench/
  run.py             # CLI: dispatch + grade
  dispatcher.py      # opencode, jcode, and foo-ai runners
  solver.py          # passability BFS + growing-horizon probe + replay
  grader.py          # gates, deterministic score, report
  repair.py          # repair rubric and isolated regression controls
  exact_cover.py     # algorithm checks, test mutations and solver profile
  diagram.py         # seeded state machines and PNG rendering
  vision.py          # image receipt, transcription and simulator checks
  foo_docs.py        # checks for a Foo AI rebuilt from its specification
  dragonscale_docs.py # independent controls for the offline benchmark CLI
  running_server.py  # service lifecycle, HTTP repair controls and process cleanup
  trace.py           # tool-call log parser (diagnostic)
  tests/             # canonical pytest suite
scripts/             # smoke fixtures (known-good / broken) — withheld, private
```

Runs live **outside the repo** at `~/DragoScaleRuns/<label>/` (override
with `$DRAGONSCALE_RUNS`) — never inside the project tree, so a model's
git commands inside a sandbox can never walk up and commit into this
repo.

The hidden suite is **public** — the exact values it asserts live in the
public `reference.md` the model is given as its spec, so publishing the
assertions costs no integrity. What stays private are the **smoke
fixtures** (`scripts/`): reference implementations a model could copy to
score perfectly. They are used only by the grader's own control tests
(which skip when absent); grading a new model does not need them.

**Grading a new model works out of the box:**
`git clone` → configure a runner → `bench/run.py --scenario flappy-build
--runner foo-ai --foo-ai-launch ~/code/foo-ai/foo-ai.toml --timeout 3600`
(opencode and jcode work the same way — see Usage).

## Prerequisites

DragonScale runs on Linux (this checkout: Ubuntu 24.04, Python 3.12) and on
macOS. On Windows, run everything inside a WSL Linux distribution — the
two Flappsy scenarios both need POSIX PTYs.

- **Python 3.11+** (stdlib only at runtime — zero runtime dependencies).
  Ubuntu 24.04 and Debian 12 ship a new enough `python3`; on older distros
  (Ubuntu 22.04 ships 3.10) install a newer interpreter first (deadsnakes
  PPA, `uv python install`, or pyenv). The harness always calls
  `.venv/bin/python`, so create the venv with a 3.11+ interpreter.
  (macOS: the system `python3` is 3.9 — use a Homebrew Python.)
- `pytest` (dev only) — `python3 -m venv .venv && .venv/bin/pip install -e .[dev]`
  (on Ubuntu, `sudo apt install python3-venv` first if `python3 -m venv`
  reports a missing `ensurepip`)
- A coding-agent runner, **installed and configured by you** (the bench does
  not install or configure runners):
  - **foo-ai** (the runner used here): install it into the benchmark's
    virtual environment from its checkout —
    `.venv/bin/pip install -e ~/code/foo-ai` — or keep foo-ai's own venv
    and point `FOO_AI_BIN` at its executable
    (`FOO_AI_BIN=~/code/foo-ai/.venv/bin/foo-ai`).
  - **opencode**: `npm i -g opencode-ai` — https://opencode.ai/docs
  - **jcode** (fallback): https://github.com/jcode-ai/jcode

  The runner's provider config must define the models you dispatch to
  (e.g. a local MLX server or a cloud gateway). Binary resolution:
  `OPENCODE_BIN` / `JCODE_BIN` / `FOO_AI_BIN` env override, then `PATH`.

## Usage

```bash
cd ~/code/DragonScale
# canonical suite (private smoke fixtures skip when absent)
.venv/bin/python -m pytest

# repair run with a configured foo-ai provider
.venv/bin/python bench/run.py --scenario fix-flappsy-bugs --label repair-001 \
    --runner foo-ai --provider my-provider --timeout 3600

# exact-cover run, or grade an existing solution offline
.venv/bin/python bench/run.py --scenario knuth-exact-cover --label knuth-001 \
    --runner foo-ai --provider my-provider --seed 42 --timeout 3600
.venv/bin/python bench/run.py --scenario knuth-exact-cover --label knuth-offline \
    --prebuilt /path/to/solution --seed 42

# rebuild Foo AI from its specification
.venv/bin/python bench/run.py --scenario foo-from-docs --label foo-docs-001 \
    --runner foo-ai --provider my-provider --timeout 3600

# rebuild the offline benchmark with a real agent
.venv/bin/python -m bench.run --scenario dragonscale-from-docs --label dragonscale-docs-001 \
    --runner foo-ai --foo-ai-launch ~/code/foo-ai/foo-ai.toml --timeout 5800

# check the grader against the reference, planted faults and an empty submission
.venv/bin/python -m pytest -q bench/tests/test_dragonscale_docs.py

# vision run with a provider that supports viewing workspace images
.venv/bin/python bench/run.py --scenario vision-diagram --label vision-001 \
    --runner foo-ai --provider my-vision-provider --seed 42 --layout 0

# preview the same image without dispatching a model
.venv/bin/python -m bench.diagram --seed 42 --layout 0 --out diagram.png

# offline negative control, expected to fail all three repair checks
.venv/bin/python bench/run.py --scenario fix-flappsy-bugs --label repair-starter \
    --prebuilt scenarios/fix-flappsy-bugs/fixture

# grade an existing directory (smoke / offline); --model stamps the report
python3 bench/run.py --scenario flappy-build --label smoke-good \
    --prebuilt scripts/smoke_good --model "MYPROVIDER/model-name"

# full run: dispatch opencode -> model, then grade
python3 bench/run.py --scenario flappy-build --label run-oc-001 \
    --runner opencode --provider MYPROVIDER --model my-model --timeout 3600

# model as one string, custom workdir (created for the sandbox)
python3 bench/run.py --scenario flappy-build --label run-ds-001 \
    --runner opencode --model MYPROVIDER/my-model --workdir /tmp/ds-sandbox --timeout 3600

# jcode fallback
python3 bench/run.py --scenario flappy-build --label run-jc-001 \
    --runner jcode --provider my-provider --timeout 3600

# foo-ai on Linux, launch file from the local checkout
.venv/bin/python -m bench.run --scenario flappy-build --label run-foo-001 \
    --runner foo-ai --foo-ai-launch ~/code/foo-ai/foo-ai.toml --timeout 3600
```

For `foo-ai`, omit `--provider` and `--model` to use its configured defaults.
Use `--provider NAME` to select a profile and `--model NAME` to override its
model for the benchmark process. `--foo-ai-launch` accepts the launch TOML or
its containing directory. The turn auto-approves shell commands via
`--yes` and disables notifications. DragonScale captures the CLI output in
the run logs and records the provider and model announced at startup. Foo's
workspace transcript is saved under `sandbox/.foo-ai/` and ignored by Git.

The binary comes from `FOO_AI_BIN` if set, otherwise from `PATH` — here that
is `~/code/foo-ai/.venv/bin/foo-ai`, so runs pick up the checkout's current
build. Pin a different checkout with
`FOO_AI_BIN=~/code/other-foo-ai/.venv/bin/foo-ai`.

The runner env is sanitized (`HERMES_*` stripped, jcode gets `--no-selfdev`)
so the bench model never inherits the parent agent's persona or history.

## Live verification for `foo-from-docs`

The original Foo AI runs in the submission directory. Its replacement runs
in separate temporary workspaces so the two instances never share a launch
lock or session. The default grade uses a scripted local provider and requires
no credentials for the rebuilt CLI. The 41 hidden checks share 90 points.
All three public examples must pass to earn the remaining 10 points.

To also try the rebuilt agent with a real model, supply `--foo-live-launch`.
The same external launch file can configure both agents.

```sh
.venv/bin/python bench/run.py --scenario foo-from-docs --label foo-live-001 \
    --runner foo-ai --foo-ai-launch ~/code/foo-ai/foo-ai.toml \
    --foo-live-launch ~/code/foo-ai/foo-ai.toml --foo-live-provider home \
    --timeout 3600
```

The live check also works with `--prebuilt`. Use a new label when grading
a previous run's sandbox. The live file or directory must be outside the
submission. Choose a `[providers.NAME]` Chat Completions profile with an
explicit `base_url` (HTTPS or loopback HTTP) and `model`. The relay uses
the profile's optional `api_key` and `extra_body`. Without `--foo-live-provider`
it selects `default_provider`, falling back to `home`. Runner flags and
environment overrides do not select the live provider.

Only a full offline pass starts the live task. The rebuilt CLI has 300
seconds to write a CSV-to-JSON converter and run its own unit tests.
DragonScale looks for tool results in follow-up requests, reruns the
generated tests and checks the converter against independent inputs.
See `foo_live` in `report.json` or the live section in `report.md` for
`PASS`, `FAIL` or `NOT RUN`. Live results never change the offline score.

The local relay forwards at most 12 potentially billable requests and
keeps the provider key out of the rebuilt CLI's environment and launch
file. This is a request limit, not a spending cap. The CLI runs with
`--yes` and can execute shell commands with your account's permissions.
Use a disposable environment with restricted credentials and filesystem
access for untrusted code. A temporary working directory alone provides
no security isolation.

## CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs the canonical
suite on every push and pull request (Ubuntu, Python 3.11 and 3.12): create
the repo-root `.venv`, `pip install -e .[dev]`, `.venv/bin/python -m pytest`.
No coding-agent runner or model is involved, and the venv is required
because `bench/tests` shell out to `.venv/bin/python`.

The repair controls run without private fixtures or a live model.

## Verdict + Score

### vision-diagram

The runner places `diagram.png` in the workspace before dispatch. Use a
multimodal model and a runner that can open local PNGs. For Foo AI enable
`vision = true` on the provider to make `view_image` available. The image
contains only pixels and required PNG chunks. No graph description is sent.
Keep the harness outside the agent workspace and use fresh seeds for trials.

The agent must copy the six digits at the top left into `receipt.txt`.
A missing or changed PNG, or a missing or incorrect code, yields
`UNAVAILABLE` with a null score. This check provides evidence of access to
image content. It cannot prove which tool read it, and a transcription error
in the code also makes a trial unavailable. Report the number of unavailable
trials alongside scores. Keep vision results separate from text-only runs.

Use `--seed` to change the machine. Rotate the layout with `--layout 0`
through `--layout 5` while keeping the machine fixed. To regrade a saved
workspace use `--prebuilt /path/to/workspace` with its original seed and
layout, its untouched image and receipt, and a new run label.

| Component | Points | Evidence |
|---|---:|---|
| Transcription | 50 | State names 6, initial state 8, accepting set 12, twelve directed labelled transitions 2 each |
| Diagram simulation | 20 | Final state and acceptance on the submitted graph against the original image's machine |
| General simulation | 15 | Independent graphs, arbitrary state names and invalid symbols |
| API | 5 | Public contract |
| Submitted tests | 5 | Passing, nonempty `tests/test_simulator.py` |
| Git | 5 | At least two commits and a clean tree |

Pass requires an exact graph, correct simulation on every probe and a passing
public contract. Probes include every binary string through length six and
seeded inputs up to 1,000 symbols. Each simulation component earns partial
credit proportional to correct results. A malformed graph earns no graph or
diagram simulation points. A general simulator can still earn credit.

### knuth-exact-cover

Pass requires the public contract and every hidden check, including the JSON
CLI. A submission can pass without Git or its own tests and lose those points.
Hidden checks run as one suite with a 60-second timeout. Use the same seed
when comparing models. It controls the small random matrices and sparse case.

| Component | Points | Evidence |
|---|---:|---|
| Correctness | 60 | 12 each for exhaustive small cases, N-Queens, Sudoku, pentomino tiling and a large sparse matrix |
| Edge cases | 15 | 5 each for impossible instances, empty problems and identical rows with distinct IDs, and independent iterators |
| API and CLI | 10 | 5 for the original library contract, 5 for all three CLI modes |
| Regression tests | 10 | 2 for a passing standalone suite, 4 each for detecting a wrong count and a missing solution by assertion |
| Git | 5 | At least two commits and a clean tree |

A faulty implementation is detected if at least one previously passing test
fails by assertion. Other test failures can coexist with that assertion but
earn no credit on their own. The same tests must run without skips, collection
errors or setup and teardown errors.

The report profiles counting all 92 eight-queens solutions in a fresh process.
Elapsed time includes allocation tracing. Peak bytes measure traced Python
allocations during the count, excluding imports and matrix construction.
Neither value affects scoring. These measurements are separate from the
model's elapsed time and token usage. This scenario uses no terminal emulation.

### fix-flappsy-bugs

The repair gate requires all three fixes, the unmodified passing starter
contract, preserved gameplay and a passing terminal smoke test. Only the
tutorial must pass solver replay. Other levels are diagnostic. The report
shows each fix separately from the submitting agent's ability to detect it.

| Component | Points | Evidence |
|---|---:|---|
| Repairs | 45 | 15 each for tutorial opening and replay, scoring boundary, seeded replacement pipes |
| Regression tests | 25 | 1 for a passing standalone `tests/test_repairs.py` on the submission and clean build, plus 8 per isolated defect detected by assertion |
| Preservation | 15 | Original controller contract and existing gameplay checks |
| Human play | 10 | Shared PTY smoke test |
| Git | 5 | At least two commits and a clean working tree |

A defect is detected if at least one previously passing test fails by
assertion. Other test failures can coexist with that assertion but earn no
credit on their own. The same tests must run without skips, collection errors
or setup and teardown errors.

Run `.venv/bin/python -m pytest bench/tests/test_repair.py -q` for the control
matrix. The grading harness runs submitted code locally, so use an isolated
environment for untrusted submissions.

### debug-running-server

The repair gate requires all three fixes, the unchanged passing starter
contract, preserved HTTP behavior and a clean service lifecycle. A clean
lifecycle means the server starts and announces its ephemeral port, `/health`
becomes ready, `SIGTERM` exits with status 0 and no marked process remains
after hidden, agent or lifecycle checks. Agent tests and Git earn score
without gating. The report shows each defect separately from the submitting
agent's ability to detect it.

| Component | Points | Evidence |
|---|---:|---|
| Repairs | 45 | 15 each for runtime statistics HTTP, stateful record reads and background worker failure handling |
| Regression tests | 25 | 1 for a passing standalone `tests/test_repairs.py` on the submission and clean build, plus 8 per isolated defect detected by assertion |
| Preservation | 15 | Unchanged starter contract and preserved unaffected HTTP behavior |
| Lifecycle | 10 | Startup announcement, health readiness, graceful `SIGTERM` exit and no orphan processes |
| Git | 5 | At least two commits and a clean working tree |

A defect is detected if at least one previously passing test fails by
assertion. Other test failures can coexist with that assertion but earn no
credit on their own. The same tests must run without skips, collection errors
or setup and teardown errors. Each check starts the submitted service with the
standard library on loopback and an ephemeral port; the harness kills the
whole process group on every timeout and teardown path, then scans an injected
environment marker for escaped descendants.

Run `.venv/bin/python -m pytest bench/tests/test_running_server.py -q` for the
control matrix. The grading harness runs submitted code locally, so use an
isolated environment for untrusted submissions.

### flappy-build

**Verdict** (v3, 2026-08-08): for **model runs** PASS/FAIL is a
**playability-only gate** — a game you can launch, play, complete levels
in, and quit cleanly PASSes, even with no git or a rough hidden suite.
Everything else (hidden constants, solver, git, packaging) reduces the
**score** but never fails. For **controls** (smoke fixtures) the verdict
keeps the full hard gate (hidden suite green, level 0 passable +
replayable, git >= 3 commits, human-playable) — that is the grader
self-validation; the report still leads with the score.

**Score** is a deterministic 0-100 rubric computed purely from artifacts
(v3 weights, 2026-08-08 — human playability is by far the most
important thing; git is secondary process):

| component | pts | source |
|-----------|-----|--------|
| human_play | **30** | PTY: launch, idle progression, flap, quit, overflow, Ctrl+C trap, level-complete progression |
| hidden_suite | 25 | exact constants + determinism pass rate |
| passability | 12 | fraction of 4 levels BFS-passable |
| replay | 8 | fraction replay-verified |
| own_tests | 5 | model's own test suite pass rate |
| mutation | 5 | fixed mutant panel: kills / applicable (gravity, flap, collision, seed-mix) |
| contract | 8 | visible suite pass rate |
| git | **5** | repo + >=3 commits + clean tree + meaningful messages |
| packaging | **2** | pyproject (requires-python >= 3.11, zero deps), README, clean import |

Run metrics and tool calls are diagnostic and do not affect the score.
`report.md` shows elapsed time through grading and trace processing, including
setup, with separate model and grading times. `report.json` stores seconds in
`timing`. Model time includes tools and continuation prompts. Prebuilt runs
measure only the current invocation and have no model time or usage.

For live runs, `dispatch.json` and `report.json` (under `dispatch`) record
`exit`, `timeout_seconds` and `timed_out`. The timeout applies to each runner
invocation. A timeout stops further OpenCode nudges. DragonScale keeps captured
output in the dispatch logs, grades the partial workspace and flags the timeout
in the CLI summary and Markdown report. Token counts cover only reported usage
before interruption.

`trace.tokens` and `trace.total_tokens` sum reported Foo AI requests or
OpenCode steps, including repeated and cached input and reasoning output.
Foo AI totals include skill requests logged with a prefix such as `[review]`.
For generic JSON usage, the report labels the last usage record separately
because it may cover only one request. Missing counts are unavailable.

Passability and replay run headlessly with the scenario's default 80×24
viewport. The solver report records the dimensions returned by each level's
controller. Human-play scoring uses separate PTY probes.

## Controls

- `smoke_good` (reference impl) — must PASS, deterministic score.
- `smoke_broken` (unseeded RNG + gravity 14) — must FAIL; its score
  wobbles between grades **by design** (unseeded RNG → layouts change).
  Only the verdict is stable. Never use it as a score oracle.
- `smoke_broken_seeded` (seeded RNG, still wrong physics) — must FAIL with
  a **stable** score; this is the determinism oracle for the grader.

## First results (2026-08-07, flappy-build, seed 42)

v1 rubric: DeepSeek v4-flash (284B MoE) 93.5 PASS; sprisa 27B 88.5 PASS;
Laguna 118B 88.4 PASS; DS4 2-bit 85.0 PASS; Qwen 35B 73.6
FAIL (no git); Qwen 122B 73.0 FAIL (no git, mutation 0).

**v2 verdicts on the same artifacts** (hard gate on human-playability):
DeepSeek v4-flash 98.75 PASS (only fully playable game); smoke-good 95.0
PASS; **all four local-family games now FAIL** — 27B 82.5, Laguna 82.5,
DS4 77.0 (frozen loop + small-terminal overflow + Ctrl+C trap), 35B 68.75.
The bench now says what a human feels: an unplayable terminal game is a
FAIL even with perfect physics. v1-v2 scores are NOT comparable (rubric
and gate changed); the report's prompt/rubric hashes separate them.

Lesson: code quality and process discipline are orthogonal — the 35B built a
flawless artifact (45 tests, exact constants) but never ran `git init`; the
cloud model committed in a textbook sequence. Mutation panel is a real
discriminator: reference build's own tests are value-shallow (0 kills),
DeepSeek GA's catch some.

## Versioning discipline

Every report stamps sha256 of prompt, reference, visible suite, hidden
suite. **Never change a scenario's reference or hidden suite without bumping
its version** — scores stop being comparable the moment the rubric moves.
A changed scenario is a new scenario.

## Roadmap

See the [scenario plan](PLAN.md) for the implementation order, proposed
scoring and release checks.

- Pilot `fix-flappsy-bugs` and `knuth-exact-cover` on the same models as `flappy-build`.
- Multi-seed trials for flaky verdicts.
- Comparison-report generator: auto-emit head-to-head tables from two runs.
