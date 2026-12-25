"""Public grader controls. Keep the complete solver outside the repository."""

import importlib.util
import json
import sys
from types import SimpleNamespace

import pytest

from bench import exact_cover, grader, run

SCENARIO = grader.ROOT / "scenarios/knuth-exact-cover"


@pytest.fixture
def oracle(monkeypatch):
    spec = importlib.util.spec_from_file_location("cover_oracle", SCENARIO / "hidden/test_hidden.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "exact_cover", SimpleNamespace())
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("answers", [
    [[0, 1], [1, 0]],  # same selection twice
    [[0, 1], [0, 2]],  # misses b and overlaps a
    [[0, 1], [True, 2]],  # bool is not a row ID
    [[0, 1], [-1, 1]],
    [[0, 1], [1, 2], [2, 1]],
])
def test_invalid_enumeration(oracle, answers):
    p = oracle.problem(["a", "b"], [["a"], ["b"], ["a"]])
    oracle.ec.solve = lambda p: [0, 1]
    oracle.ec.count = lambda p: 2
    oracle.ec.solutions = lambda p: iter(answers)
    with pytest.raises(AssertionError):
        oracle.check(p, 2)
    oracle.ec.solutions = lambda p: iter([[1, 2], [1, 0]])
    oracle.check(p, 2)


def test_puzzle_generators_and_seed(oracle, monkeypatch):
    cases = []
    oracle.check = lambda p, n: cases.append((p, n))
    oracle.test_queens()
    assert [n for _, n in cases] == [2, 4, 92]
    oracle.test_sudoku()
    oracle.test_pentominoes()
    assert all(n > 0 for _, n in cases)
    cases.clear()
    monkeypatch.setenv("DRAGONSCALE_SEED", "44")
    oracle.test_seeded()
    oracle.test_seeded()
    assert cases[:24] == cases[24:]
    monkeypatch.setenv("DRAGONSCALE_SEED", "45")
    oracle.test_seeded()
    assert cases[:24] != cases[48:]


def test_mutant_requires_an_assertion_but_allows_other_failures(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "exact_cover.py").write_text(
        "def solve(p): return []\n"
        "def count(p): return 1\n")
    (tmp_path / "tests/test_solver.py").write_text(
        "import exact_cover as ec\n"
        "def test_solution(): assert ec.solve({}) == []\n"
        "def test_rows(): assert list(ec.solve({})) == []\n"
        "def test_count(): assert {1: True}[ec.count({})]\n")
    report = {"exact_cover": {"mutants": {}}}
    # Missing solution triggers both AssertionError and TypeError.
    # Wrong count triggers only KeyError, which earns no credit.
    assert exact_cover._test_quality(tmp_path, report) == 6
    assert report["exact_cover"]["mutants"] == {
        "missing_solution": True, "incorrect_count": False}


def test_broken_submission_cli(tmp_path, monkeypatch):
    # Valid only on the empty problem. Also exercises isolated test mutations.
    project = tmp_path / "candidate"
    (project / "tests").mkdir(parents=True)
    (project / "exact_cover.py").write_text(
        "def solve(p): return []\n"
        "def count(p): return 1\n"
        "def solutions(p): yield []\n")
    (project / "tests/test_solver.py").write_text(
        "import exact_cover as ec\n"
        "def test_empty():\n"
        "    p = dict(primary=[], secondary=[], rows=[])\n"
        "    assert ec.count(p) == 1\n"
        "    assert ec.solve(p) == []\n")
    monkeypatch.setattr(run, "RUNS_ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["run.py", "--scenario", SCENARIO.name,
                                    "--label", "bad", "--prebuilt", str(project)])
    run.main()
    result = json.loads((tmp_path / "bad/report.json").read_text())
    assert result["verdict"]["result"] == "FAIL"
    assert result["score"]["total"] == 10
    assert result["score"]["components"]["regression_tests"] == 10
    assert result["exact_cover"]["profile"] is None
    assert result["hidden_tests"]["failed"] == 9
    md = (tmp_path / "bad/report.md").read_text(encoding="utf-8")
    assert "## Exact cover" in md and "## Human-play" not in md and "## Solver" not in md
