# DragonScale scenario roadmap

**Implemented — `fix-flappsy-bugs`, `knuth-exact-cover`, `vision-diagram` and `foo-from-docs`**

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
| 10 | [`dragonscale-from-docs`](#10-dragonscale-from-docs-proposed) | Can it rebuild the benchmark from its specification? | Independent checks of scores, verdicts and run records |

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

## 10. dragonscale-from-docs (proposed)

**Deferred until the `foo-from-docs` baseline is recorded.** Keep the two
experiments separate. One asks an agent to rebuild the Foo AI console program.
The other asks it to build a benchmark that can reliably judge someone else's
work. A successful rebuild should let a reviewer reproduce a score and tell
whether the agent finished, timed out or left incomplete evidence.

### First version

Give the agent a versioned snapshot of DragonScale's public specification,
one small example scenario, a scripted Foo AI executable, sample logs and
reports, and public contract tests. Withhold DragonScale's source, private
controls and expected answers. Follow the [Foo rebuild scope document](scenarios/foo-from-docs/fixture/reference.md)
when writing the new fixture's `reference.md`.

Ask for a Python CLI that grades an existing submission with `--prebuilt`
and runs a fresh task with `--runner foo-ai` against the scripted executable.
Both paths must produce machine-readable JSON and a readable Markdown report.
Use no live provider, credentials or network. Leave terminal emulation, game
solvers, image generation and other runners outside the first version.

### Documentation to write first

Create `scenarios/dragonscale-from-docs/fixture/docs/README.md` as a reading
guide. Describe observable behavior and give worked examples for one
successful run and one interrupted run. The planned documents below live in
the same directory.

| Planned document | Questions the specification must answer |
|---|---|
| `architecture.md`, `scenario.md` | What happens from setup through grading? Which files are supplied, generated or private? |
| `command-line.md`, `workspace.md` | Which flags, defaults, exit codes and paths apply? When must a command refuse to overwrite evidence? |
| `dispatch.md` | How is Foo launched? What survives a timeout? How does offline grading differ? |
| `grading.md` | How do test outcomes, mutation checks, partial credit and mandatory gates determine score and verdict? |
| `metrics.md`, `reports.md` | Which usage lines count? How are missing values, timings, defects and partial results represented? |
| `reproducibility.md` | Which inputs are hashed? Which fields must agree across reruns with the same seed and version? |

### Independent grading

The trusted outer evaluator runs the candidate CLI in a disposable workspace.
Keep the answer key outside that workspace. Compare its reports, exit status
and file changes with independently worked examples. The candidate's own
verdict is an output to check. Only the outer evaluator awards points.

| Hidden control | Required observation |
|---|---|
| Known good and broken submissions | Exact expected scores and verdicts, including a high score with a failed mandatory gate |
| Empty suite or collection error | No credit for passing tests |
| Mutation causes both an assertion failure and a TypeError | Credit the assertion if the original suite passed and the same tests ran |
| Mutation causes only a TypeError | No detection credit |
| Scripted runner prints usage, then stalls | Preserve partial logs and usage, flag the timeout and grade available work |
| Parent and `[review]` usage lines | Count each request once. Missing usage stays unavailable |
| Prebuilt source equals the destination | Refuse the operation and preserve a sentinel file |
| Same submission and seed twice | Identical scores, verdicts and component results. Ignore timestamps and measured durations |

Proposed weights out of 100 are grading and verdicts 25, dispatch and timeouts
15, test execution 15, CLI and workspace 10, metrics 10, reports 10,
reproducibility 10, and submitted tests and Git discipline 5. Require correct
control verdicts, visible timeouts, preserved evidence and deterministic scores
to pass. Calibrate the weights and gates before freezing v1.

### Pickup checklist

- [ ] Record the `foo-from-docs` baseline with model, revisions, seed, budget,
      usage, outcome and report location. Note unclear requirements found during the run.
- [ ] Write the core specification and check the worked examples against the
      current CLI. Resolve discrepancies before freezing the fixture.
- [ ] Build good and deliberately faulty controls. Verify the trusted evaluator
      catches each planted defect and accepts the reference implementation.
- [ ] Freeze the fixture, tests and rubric under `scenarios/dragonscale-from-docs/`
      and record their hashes. Run one pilot from the public materials alone.
- [ ] Classify failures as implementation defects, documentation gaps or grader
      defects. Version changes that affect comparisons.

If v1 distinguishes implementations reliably, add grading for
`knuth-exact-cover` and `fix-flappsy-bugs` in v2. Later, ask the rebuilt
benchmark to grade a rebuilt Foo AI and independently verify both results.
Keep the benchmark's own rebuild scenario out of that run to avoid recursion.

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
