"""Independent solution checks. Never require a particular search order."""

import json
import os
import random
import subprocess
import sys
from copy import deepcopy
from itertools import combinations, islice, permutations, product

import exact_cover as ec


def problem(primary, rows, secondary=()):
    return {"primary": list(primary), "secondary": list(secondary), "rows": list(rows)}


def valid(p, ids):
    if not isinstance(ids, list) or not all(type(i) is int and 0 <= i < len(p["rows"]) for i in ids):
        return False
    names = [name for i in ids for name in p["rows"][i]]
    return len(names) == len(set(names)) and set(p["primary"]) <= set(names)


def check(p, expected):
    """Known cardinality + valid distinct witnesses proves completeness."""
    original = deepcopy(p)
    first = ec.solve(p)
    assert valid(original, first) if expected else first is None
    n = ec.count(p)
    assert type(n) is int and n == expected
    it = ec.solutions(p)
    assert iter(it) is it
    answers = list(islice(it, expected + 1))
    assert len(answers) == expected
    assert all(valid(original, ids) for ids in answers)
    assert len({tuple(sorted(ids)) for ids in answers}) == expected
    assert p == original


def test_seeded():
    rng = random.Random(int(os.environ.get("DRAGONSCALE_SEED", 42)))
    for _ in range(24):
        primary = [f"p{i}" for i in range(rng.randint(1, 6))]
        optional = ["x", "y"]
        rows = []
        for _ in range(rng.randint(3, 10)):
            row = [rng.choice(primary)]
            row += [c for c in primary + optional if c not in row and rng.random() < .22]
            rng.shuffle(row)
            rows.append(row)
        p = problem(primary, rows, optional)
        # Exhaustive subset oracle for tiny matrices only.
        total = sum(valid(p, list(ids)) for k in range(len(primary) + 1)
                    for ids in combinations(range(len(rows)), k))
        check(p, total)


def queens(n):
    primary = [f"{kind}{i}" for kind in "rc" for i in range(n)]
    secondary = [f"d{i}" for i in range(1 - n, n)] + [f"s{i}" for i in range(2*n - 1)]
    rows = [[f"r{r}", f"c{c}", f"d{r-c}", f"s{r+c}"] for r, c in product(range(n), repeat=2)]
    return problem(primary, rows, secondary)


def test_queens():
    for n in (4, 6, 8):
        expected = sum(len({r + c for r, c in enumerate(cols)}) == n
                       and len({r - c for r, c in enumerate(cols)}) == n
                       for cols in permutations(range(n)))
        check(queens(n), expected)


def test_sudoku():
    # A 4x4 Sudoku with givens. Count independently by permuting each row.
    givens = {(0, 1): 2, (2, 3): 3, (3, 0): 3}
    digits = range(1, 5)
    rows = [[f"cell{r}{c}", f"r{r}{d}", f"c{c}{d}", f"b{r//2*2+c//2}{d}"]
            for r, c in product(range(4), repeat=2) for d in digits
            if givens.get((r, c), d) == d]
    options = [[a for a in permutations(digits)
                if all(a[c] == givens.get((r, c), a[c]) for c in range(4))]
               for r in range(4)]
    expected = sum(all(len(set(col)) == 4 for col in zip(*grid)) and
                   all(len({grid[r+i][c+j] for i, j in product(range(2), repeat=2)}) == 4
                       for r, c in product((0, 2), repeat=2))
                   for grid in product(*options))
    assert expected > 0
    check(problem(sorted(set().union(*rows)), rows), expected)


def test_pentominoes():
    # Tile 3x5 with a straight pentomino and two labelled L pieces.
    cells = [f"{r},{c}" for r in range(3) for c in range(5)]
    straight = [cells[i:i+5] for i in (0, 5, 10)]
    elbows = [[f"{r},{c}" for c in range(x, x + 4)] + [f"{r+dy},{x+foot}"]
              for r, dy, x, foot in product(range(3), (-1, 1), (0, 1), (0, 3))
              if 0 <= r+dy < 3]
    rows = [["I", *a] for a in straight] + [[name, *b] for name in ("L1", "L2") for b in elbows]
    expected = sum(len(set(a+b+c)) == 15 for a, b, c in product(straight, elbows, elbows))
    assert expected > 0
    check(problem(cells + ["I", "L1", "L2"], rows), expected)


def test_sparse():
    # Each anchor forces its paired payload, ruling out all distractors.
    rng = random.Random(int(os.environ.get("DRAGONSCALE_SEED", 42)))
    anchors = [f"anchor{i}" for i in range(100)]
    payload = [f"value{i}" for i in range(100)]
    rows = [[a, b] for a, b in zip(anchors, payload)]
    rows.extend(rng.sample(payload, 3) for _ in range(500))
    rng.shuffle(rows)
    check(problem(anchors + payload, rows), 1)


def test_unsatisfiable():
    check(queens(3), 0)
    check(problem(["a", "b"], [["a", "x"], ["b", "x"]], ["x"]), 0)
    check(problem(["a", "b", "c"], [["a", "b"], ["b", "c"], ["c", "a"]]), 0)


def test_identity():
    check(problem([], [], ["unused"]), 1)
    check(problem(["a", "b"], [["a"], ["a"], ["b"], ["b"]], ["unused"]), 4)


def test_independence():
    p = problem(["a", "b"], [["a"], ["a"], ["b"], ["b"]])
    before = deepcopy(p)
    it = ec.solutions(p)
    first = next(it)
    assert p == before
    check(p, 4)
    answers = [first, *islice(it, 4)]
    assert len(answers) == 4
    assert {tuple(sorted(s)) for s in answers} == set(product((0, 1), (2, 3)))
    assert p == before
    # Sample a prefix of a much larger product without asking for all covers.
    cols = [str(i) for i in range(16)]
    large = problem(cols, [[c] for c in cols for _ in range(2)])
    prefix = list(islice(ec.solutions(large), 5))
    assert all(valid(large, ids) for ids in prefix)
    assert len({tuple(sorted(ids)) for ids in prefix}) == 5


def test_cli():
    for p, n in ((queens(4), 2), (queens(2), 0), (problem([], []), 1)):
        for mode in ("solve", "count", "all"):
            result = subprocess.run([sys.executable, "-m", "exact_cover", mode],
                                    input=json.dumps(p), capture_output=True, text=True, timeout=5)
            assert result.returncode == 0, result.stderr[-500:]
            value = json.loads(result.stdout)
            if mode == "solve":
                assert valid(p, value) if n else value is None
            elif mode == "count":
                assert type(value) is int and value == n
            else:
                assert isinstance(value, list) and len(value) == n
                assert all(valid(p, ids) for ids in value)
                assert len({tuple(sorted(ids)) for ids in value}) == n


if __name__ == "__main__":
    # Fresh process, excluding interpreter startup and problem construction.
    import time
    import tracemalloc
    matrix = queens(8)
    tracemalloc.start()
    start = time.perf_counter()
    result = ec.count(matrix)
    elapsed = time.perf_counter() - start
    peak = tracemalloc.get_traced_memory()[1]
    if type(result) is int and result == 92:
        print(json.dumps({"seconds": elapsed, "peak_bytes": peak}))
