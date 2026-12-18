"""Public examples. Any solution order is valid."""

from copy import deepcopy

import exact_cover as ec


def test_optional_column():
    p = {"primary": ["a", "b"], "secondary": ["x"],
         "rows": [["a", "x"], ["b", "x"], ["a"], ["b"]]}
    before = deepcopy(p)
    expected = {(0, 3), (1, 2), (2, 3)}
    assert tuple(sorted(ec.solve(p))) in expected
    it = ec.solutions(p)
    assert iter(it) is it
    results = [tuple(sorted(s)) for s in it]
    assert len(results) == 3 and set(results) == expected
    assert ec.count(p) == 3
    assert p == before


def test_impossible():
    p = {"primary": ["a"], "secondary": [], "rows": []}
    assert ec.solve(p) is None
    assert list(ec.solutions(p)) == []
    assert ec.count(p) == 0


def test_empty():
    p = {"primary": [], "secondary": [], "rows": []}
    assert ec.solve(p) == []
    assert list(ec.solutions(p)) == [[]]
    assert ec.count(p) == 1
