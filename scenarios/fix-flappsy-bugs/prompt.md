# Repair Flappsy

You're maintaining an existing terminal game. Players report three problems
even though the starter tests pass.

- In the tutorial, a wall appears to have no opening.
- In some positions the score changes while the bird still overlaps a pipe.
- After the opening pipes, recorded games diverge from the expected seeded
  layouts. Players using different seeds sometimes see identical replacements.

Reproduce each problem and repair the game in this directory. Use section 4 of
`reference.md` for the rules. Preserve the public GameController API, the core
world types and functions, level tuning, terminal controls and existing tests.
Keep the runtime standard-library only. Do not replace the game or special-case
test inputs.

1. Initialize Git here if necessary and commit the starting state.
2. Add self-contained pytest regressions in **tests/test_repairs.py**. Use
   plain assertions on behavior. This file will also run by itself against
   other builds of the same game. Avoid source inspection, private helpers,
   external fixtures and imports from other test files. You may construct
   states with `game.core.make_world`, `Pipe`, `dataclasses.replace` and
   exercise `step_world` or the controller.
3. Run `python3 -m pytest -q` and verify that the game still works. Summarize
   each cause, fix and verification command in `REPAIRS.md`.
4. Commit your repairs and tests with descriptive messages. Leave a clean tree.

When finished, end your response with the exact line

JOB COMPLETE
