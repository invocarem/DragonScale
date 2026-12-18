"""One independently reported check per issue. Avoid relying on another repair."""

import json
import subprocess
import sys
from dataclasses import replace
from random import Random

from game import core
from game.controller import GameController


def test_opening():
    for height in (18, 24, 33):
        ctl = GameController(width=80, height=height)
        for seed in (42, 0, 173):
            ctl.reset(0, seed)
            middle = (height - 4) // 2
            pipes = ctl.state()["pipes"]
            assert [p["gap_y"] for p in pipes[:2]] == [middle, middle - 2]


def test_scoring():
    for level in range(4):
        world = core.make_world(level, 12)
        # The right edge is exactly at the bird when the left edge is 7.
        for offset in (0.25, 0.0, -0.25):
            pipe = core.Pipe(7 + offset + world.definition.speed, 12)
            after = core.step_world(replace(world, pipes=(pipe,)))
            assert after.score == int(offset < 0)
            assert after.pipes[0].scored == (offset < 0)
            later = core.step_world(core.step_world(after))
            assert later.score == 1 and later.pipes[0].scored


def _replay():
    # On level 1 the first pipe is replaced at tick 50. The tutorial
    # opening and the exact-boundary scoring case cannot affect this run.
    ctl = GameController(width=80, height=24)
    results = []
    for seed in (42, 173, 42):
        ctl.reset(1, seed)
        for _ in range(50):
            state = ctl.state()
            targets = [p for p in state["pipes"] if 10 <= p["x"] < 50]
            gap = min(targets, key=lambda p: p["x"])["gap_y"] if targets else 13.5
            ctl.step("FLAP" if state["bird"]["y"] > gap else "NONE")
        results.append(next(p["gap_y"] for p in ctl.state()["pipes"] if p["x"] == 88))
    return results


def test_respawn():
    # Force a replacement without needing to fly past the broken opening.
    for level, gap in enumerate((12, 9, 8, 7)):
        for seed, tick, height in ((42, 73, 24), (91, 118, 31), (-7, 319, 26)):
            world = core.make_world(level, seed, 80, height)
            before = replace(world, tick=tick - 1, pipes=(core.Pipe(-4, 10, True),))
            low = 3 + gap // 2
            high = max(low, height - 4 - 3 - gap // 2)
            expected = Random(seed + level * 1009 + tick).uniform(low, high)
            for action in ("NONE", "FLAP", "NONE"):
                pipe, = core.step_world(before, action).pipes
                assert pipe.x == 88 and not pipe.scored
                assert abs(pipe.gap_y - expected) < 1e-10

    expected = [Random(seed + 1009 + 50).uniform(7, 13) for seed in (42, 173, 42)]
    assert _replay() == expected
    fresh = subprocess.check_output([sys.executable, __file__], timeout=10, text=True)
    assert json.loads(fresh.splitlines()[-1]) == expected


if __name__ == "__main__":
    print(json.dumps(_replay()))
