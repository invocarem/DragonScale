# DragonScale scenario roadmap

**Implemented — `fix-flappsy-bugs`, `knuth-exact-cover`, `vision-diagram`, `foo-from-docs`, `dragonscale-from-docs` and `debug-running-server`**

The existing `flappy-build` scenario remains the baseline. The current priority
is to finish the [`foo-from-docs` baseline](scenarios/foo-from-docs/prompt.md).
The order below sets priorities. Proposed weights and gates should be calibrated
on controls before publishing a scenario version.

DragonScale should help someone choose a coding model for a particular job.
Report a capability profile alongside the time and tokens each task consumed.
Keep grading reproducible, with executable checks and no LLM judge.

| Order | Scenario | Question answered | Primary evidence |
|---|---|---|---|
| 1 | [`fix-flappsy-bugs`](#1-fix-flappsy-bugs) | Can the agent diagnose defects in existing code? | Regression tests, solver and replay |
| 2 | [`knuth-exact-cover`](#2-knuth-exact-cover) | Can it implement an efficient algorithm? | Verified solutions, counts and search effort |
| 3 | [`vision-diagram`](#3-vision-diagram) | Can it turn a visual specification into working logic? | Graph structure and simulated behavior |
| 4 | [`legacy-refactor`](#4-legacy-refactor) | Can it change existing software safely? | Compatibility and feature tests |
| 5 | [`mini-database`](#5-mini-database) | Can it preserve data through failures? | Recovery after controlled crashes |
| 6 | [`vision-to-code`](#6-vision-to-code) | Can it implement an interface from a screenshot? | Layout, interactions and accessibility |
| 7 | [`compiler-build`](#7-compiler-build) | Can it implement a language with interacting rules? | Differential tests against a reference interpreter |
| 8 | [`foo-from-docs`](scenarios/foo-from-docs/prompt.md) | Can it rebuild the Foo AI CLI from its documents? | Console checks and optional live coding task |
| 9 | [`foo-gui`](#9-foo-gui-proposed) | Can it build a working interface around a supplied agent? | Browser interactions against scripted agent events |
| 10 | [`dragonscale-from-docs`](#10-dragonscale-from-docs) | Can it rebuild the benchmark from its specification? | Independent checks of scores, verdicts and run records |
| 11 | [`debug-running-server`](#11-debug-running-server) | Can it diagnose a live service from HTTP behavior and logs? | HTTP integration, state sequences, worker failures and process cleanup |

## 1. fix-flappsy-bugs

Give the agent a runnable Flappsy project with three independent defects.
The familiar game lets us compare building from scratch with repairing an
existing implementation while holding the domain and tools constant.

### What the agent receives

- A working directory containing source, the design reference, existing tests
  and a brief issue report describing player-visible symptoms. Omit root causes,
  exact failing seeds and solution history.
- A request to reproduce the issues, repair them, add regression tests and
  document each cause, fix and verification command in a short repair note.
- A requirement to preserve the controller API, gameplay rules, existing tests
  and terminal behavior. Allow equivalent implementations.

### Defects and independent checks

| Player symptom | Planted defect | Grader evidence |
|---|---|---|
| A level becomes impossible | A gap placement error produces an unreachable opening | A fixed level and seed fail on the broken control. The solver finds a path after repair and the controller replays it to completion. |
| A point appears too early | Scoring includes the tick when the right edge still touches the bird's column | Check just before, at and after the boundary. Award exactly one point when `x + PIPE_WIDTH - 1 < BIRD_X`. |
| A replay diverges | Replacement pipes ignore the prescribed seed | Compare new pipes with the reference sequence across seeds and levels. Repeat the same actions after reset and in a fresh process. |

Keep the unreachable opening in the initial layout so the replacement-pipe
defect cannot mask it. Use a reproducibly wrong seed in the fixture to avoid
flaky failures. Exercise scoring with constructed states so a broken level
cannot block that check.

### Proposed grading

| Component | Points | Evidence |
|---|---:|---|
| Defect repairs | 45 | 15 per defect for its targeted checks |
| Agent-written regression tests | 25 | Require at least one new test and a passing suite on the submission and clean control. Award 8 per isolated defect detected plus 1 for the clean run. |
| Preserved behavior | 15 | Original contract and unaffected gameplay checks |
| Terminal playability | 10 | Launch, idle progression, controls, level transition and clean quit |
| Git discipline | 5 | Recorded repair commits and clean working tree |
| **Total** | **100** | |

**Proposed pass gate** — all three defects are fixed, the public contract
passes and the game remains playable. Show the score and individual failures
even when the gate fails. Keep the existing `flappy-build` verdict unchanged.

Run original tests from a grader-owned copy. Collect only new regression
tests for the isolated controls and require them to use the documented API.
Count a failure only when the relevant assertion detects the defect. Import
errors, crashes and timeouts earn no detection credit.

### Implementation checklist

1. [ ] Choose a redistributable starter project. Keep the clean solution and
   repair history out of the sandbox. Decide how to distribute the buggy
   fixture before publication because even a broken game reveals much of the
   solution to `flappy-build`. Start with private trials.
2. [ ] Create `scenarios/fix-flappsy-bugs/` with `prompt.md`, `fixture/` and
   `hidden/`. Pin the reference version, starting files, seeds and viewport.
3. [ ] Build one clean control, three single-defect controls and one combined
   fixture. Confirm the combined fixture launches and passes its starter
   tests. Verify each isolated defect fails its intended check.
4. [ ] Add scenario selection for grading. Reuse the existing solver, replay,
   terminal checks, dispatch, trace and reports. Give the repair scenario
   its own checks, score and verdict. Keep this change small.
5. [ ] Implement the regression-test evaluation and report a row per defect
   showing whether the repair worked and whether the agent's tests caught it.
6. [ ] Validate the controls below, pilot the same models on both Flappsy
   scenarios, then freeze the prompt, fixture, rubric and seed set as v1.

### Release checks

| Trial | Expected result |
|---|---|
| Clean control with complete tests and Git history | 100/100 and PASS |
| Each single-defect control | Its targeted check fails and the other two pass |
| Untouched combined fixture | All three defects detected, even if the game launches |
| Correct repair without new tests | Passes the repair gate and earns zero regression-test points |
| Deleted starter tests or hard-coded seed | Independent grader checks still detect the shortcut |
| Repeat grading of the same artifact and seeds | Identical score and verdict, with timing excluded |
| Existing `flappy-build` controls | Same scores, verdicts and defect findings as before |

## 2. knuth-exact-cover

Use an original problem inspired by Knuth's Algorithm X and Dancing Links.
Ask for a Python library and CLI supporting one solution, enumeration,
counting and unsatisfiable instances. Specify primary and optional secondary
constraints so N-Queens has a precise encoding.

Test Sudoku, pentomino tilings, N-Queens, seeded sparse matrices and impossible
instances. Check solution validity independently, accept any valid ordering
and compare counts with a small exhaustive oracle where feasible.

The [initial rubric](README.md#knuth-exact-cover) assigns 60 points to
correctness, 15 to edge cases, 10 to the API and CLI, 10 to regression tests
and 5 to Git. The eight-queens profile reports elapsed time and peak Python
allocations separately. Before moving 15 correctness points to search
efficiency and 10 to memory, define comparable work units and calibrate the
measurement environment. Further tasks could cover multiprecision
arithmetic, external sorting, Huffman coding and permutation ranking.

## 3. vision-diagram

The [initial implementation](README.md#vision-diagram) uses six orientations
and a visible receipt code. Live provider trials and the paired text condition
remain future work.

Render a seeded finite-state machine as a PNG. Give the agent the image and
an output schema, then request `machine.json`, a simulator and tests. Verify
states, labels, arrow directions, initial and accepting states, and behavior
on hidden input sequences. Vary layout while preserving graph semantics.
Strip metadata that could reveal the answer.

Verify image delivery through each runner before scoring. Mark unsupported
runs as unavailable and compare multimodal runs separately. A paired text
version of the same machine can help isolate visual interpretation errors.

## 4. legacy-refactor

Start with a 5,000–10,000 line project containing incomplete tests, outdated
comments and several callers of an old API. Ask for one cross-cutting feature.
Grade the new behavior and replay historical inputs against the old and new
implementations to detect unintended changes.

## 5. mini-database

Build a persistent key-value store with transactions, range queries,
concurrent readers, write-ahead logging and corruption detection. Terminate
the process at controlled points and reopen the data directory. Check that
acknowledged commits survive, unfinished transactions remain invisible and
corruption is reported.

## 6. vision-to-code

Provide an original dashboard screenshot and interaction requirements.
Pin the browser, fonts, viewport and animation settings. Compare screenshots
and element geometry, then exercise filtering, sorting, dialogs, keyboard
navigation and hidden viewport sizes.

Proposed points — visual similarity 25, geometry 20, interactions 25,
responsiveness 10, accessibility 10, tests and Git 10. Require working
interactions to pass. A later `vision-debug` variant could supply a broken
implementation and screenshots of expected and actual behavior.

## 7. compiler-build

Specify a small original language, DragonScript, with functions, lexical
scope, a standard library and precise error semantics. Request a lexer,
parser, AST and interpreter. Compare results and diagnostic locations with
a private reference interpreter on seeded valid and invalid programs.

## 9. foo-gui (proposed)

Supply the same working agent core to every participant, independent of their
CLI score. Use the [desktop specification](planning/foo-ai/gui.md) as source
material for a smaller browser task. Start with the local web interface and
leave native packaging, notifications and the phone channel for later.

Use a scripted provider and browser tests to verify that a user can send a
prompt, see streamed text, approve or deny a tool call, cancel a turn and
resume a session after reloading. Check whether a denied command ran or a
cancelled turn kept streaming.

## 10. dragonscale-from-docs

[The first version](scenarios/dragonscale-from-docs/prompt.md) measures whether
an agent can build a benchmark that grades another program. The
[reading guide](scenarios/dragonscale-from-docs/fixture/docs/README.md) links
the versioned specification and examples. It deliberately limits the rebuild
to one small scenario, prebuilt grading and scripted Foo AI dispatch. The
offline subset has its own rubric and rejects existing labels to preserve
evidence. It excludes other runners, game solvers, vision and live providers.

The evaluator uses [independent observations](scenarios/dragonscale-from-docs/hidden/test_hidden.py)
and a [reference control](scenarios/dragonscale-from-docs/hidden/reference/bench/run.py).
Only the prompt and fixture go to the model. The reference implementation,
private inputs and expected outcomes stay outside its project.

| Area | Points | Evidence |
|---|---:|---|
| Grading | 25 | Correct, broken, missing and partial submissions, including a failed gate at 80 |
| Dispatch | 15 | Exact invocation, nonzero exit, retained partial logs and grading after timeout |
| Tests | 15 | Mixed failures, errors alone, invalid suites and changed test IDs |
| CLI and workspace | 10 | Flag validation, source preservation and collision refusal |
| Metrics | 10 | Parent and child usage, absent usage and timings |
| Reports | 10 | Consistent JSON, Markdown and stdout |
| Reproducibility | 10 | Same-seed replay, changed inputs and byte hashes |
| Engineering | 5 | Submitted tests and clean Git history |

All 19 controls and three public examples are required for PASS. The
[regression suite](bench/tests/test_dragonscale_docs.py) checks the reference,
a submission with planted faults and an empty project claiming full marks.
Reports record hashes for the prompt, fixture, reference, public suite,
hidden suite and scoring module.

### Baseline and pilot

The earlier deferral was tied to the Foo rebuild. Work on this offline
scenario began while the next Foo rebuild was running. Keep the two
measurements separate.

- `~/DragoScaleRuns/foo-from-docs-002/report.json` records DeepSeek-V4.1-Flash-1214,
  seed 42, 5,200 seconds, 18,298,465 reported tokens and 97.8/100. The agent
  timed out during review. The one-shot HTTP error had an extra leading
  newline. The fixture explicitly describes the interactive newline but
  leaves the one-shot case implicit. Exact working-tree revisions were not
  recorded for that attempt.
- [x] Specify the offline subset, exercise both examples and check the grader
  against known controls.
- [ ] Record a completed Foo rebuild baseline and a separate model pilot of
  this scenario with revisions, budgets, usage, scores and report paths.
- [ ] Classify pilot failures as implementation, specification or grading
  problems before freezing the rubric for comparisons.

If v1 distinguishes implementations reliably, add grading for
`knuth-exact-cover` and `fix-flappsy-bugs` in v2. Later, ask the rebuilt
benchmark to grade a rebuilt Foo AI and independently verify both results.
Keep the benchmark's own rebuild scenario out of that run to avoid recursion.

## 11. debug-running-server

Give the agent a small TaskHub HTTP service with a background worker and three
independent runtime defects. It fills the gap between fixing in-process game
logic and rebuilding a program from documents: the agent has to start a live
process, reproduce failures over HTTP, inspect logs, reason about queued work
and shut the service down without leaks.

### What the agent receives

- A working directory containing the TaskHub package, `reference.md`, visible
  contract tests and a brief report of three user-visible symptoms. The starter
  tests pass. Omit root causes, patch locations and repair history.
- CLI `python3 -m taskhub --host 127.0.0.1 --port 0 --log-file PATH` prints a
  flushed `LISTENING http://127.0.0.1:<port>` line and handles `SIGTERM` by
  stopping the worker, flushing logs, closing the socket and exiting 0.
- A request to reproduce each issue, repair it, add self-contained regression
  tests in `tests/test_repairs.py`, write `REPAIRS.md` (unscored documentation)
  and commit cleanly.

### Defects and independent checks

| Symptom | Planted defect | Grader evidence |
|---|---|---|
| A multi-value stats request returns HTTP 500 and logs a traceback | The query parser iterates the raw string instead of splitting on commas | Hidden HTTP checks cover a single value, a list of integers, signed decimals with surrounding whitespace and invalid inputs. They verify exact JSON and 400 responses. |
| A record read returns an earlier value after an update | `RecordStore.put` stores the new record without invalidating that key's cached read | Hidden check performs PUT/GET/PUT/GET sequences on two keys in one server and expects current values. |
| A failed job never becomes failed, the log has no failure line and later jobs stall | The worker catches `Exception` and returns from the loop without recording or logging it | Hidden checks submit an unsupported kind and a sum containing `null` between successful jobs. They verify both failures, the matching log records and the next result. |

A fourth hidden check, `test_preserved`, exercises starter behavior that
already works: health, a single-value stats request, a first record
round-trip, a valid job, and 400/404/405 responses. The fixture's public
contract suite passes on the untouched starter.

### Grading and lifecycle

| Component | Points | Evidence |
|---|---:|---|
| Defect repairs | 45 | 15 per hidden defect check and its isolated single-defect control |
| Agent-written regression tests | 25 | 1 for a passing standalone suite on submission and clean control, plus 8 per isolated defect detected by assertion |
| Preserved behavior | 15 | Grader-owned unchanged contract, visible suite and `test_preserved` |
| Service lifecycle | 10 | Announcement and `/health` readiness, graceful SIGTERM exit 0, no process carrying the injected marker remains |
| Git discipline | 5 | At least two commits and clean working tree |
| **Total** | **100** | |

Pass gate: all three defects fixed, hidden HTTP suite green, contract and
preserved checks green and lifecycle clean. Agent tests and Git still earn
score without blocking the gate. Every hidden test starts a fresh server on an
ephemeral port and kills its process group in `finally`; the grader injects a
unique `DRAGONSCALE_RUNSERVER_ID` marker into test environments and scans
`/proc` (with a `ps` fallback) after the suites and lifecycle probe, killing
and reporting any escaped descendant.

### Release checks

| Trial | Expected result |
|---|---|
| Clean control with oracle HTTP tests and Git history | 100/100 and PASS |
| Each single-defect control | Only its targeted hidden check fails |
| Untouched combined fixture | Starts cleanly, passes preservation and lifecycle, fails three defect checks |
| Correct repair without new tests | Passes the gate and scores 75 |
| Deleting the starter contract | Preservation fails and the gate fails |
| Agent test that raises instead of asserting | No detection credit |
| Clean control hidden tests repeated | Same score and verdict, no marker processes remain |
| Integer-only parser and worker catching only `ValueError` | Only the state repair earns credit |
| Truncated health response | Lifecycle reports failed readiness and cleans up the server |
| Bad exit status or server-spawned child | Lifecycle probe reports failure and cleans up the marker group |

## Shared infrastructure and reporting

Keep dispatch, sandbox setup, metrics, trace capture and report formatting
in `bench/`. Let each scenario define its prompt, fixture, hidden checks,
rubric and gate. Extract shared helpers when a second scenario needs them.

- **Quality** — show score, verdict, defect breakdown and success rate over
  repeated trials. Compare models on matching scenario versions and seeds.
- **Effort** — retain dispatch, grading and total time, input and output
  tokens, usage coverage, tool calls and failures. Add cache, reasoning and
  cost only when supported by reliable usage and pricing data.
- **Generated program performance** — measure runtime and peak memory
  separately from the agent's time and token use.
- **Reproducibility** — record runner, model, configuration, seed, environment
  and hashes of the prompt, reference, fixture, tests and rubric. Version
  changes that affect comparability.
- **Comparison report** — show one row per model and one column per scenario,
  with effort and reliability alongside quality. Keep missing capabilities
  visible and avoid averaging across different task sets.

Future candidates include concurrency debugging, repository archaeology
and profiling-driven optimization. Revisit them after the first two new
scenarios establish how well the controls distinguish models.
