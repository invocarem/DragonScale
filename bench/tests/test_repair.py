"""Controls for the repair scenario. No model dispatch or private files needed."""

import json
import os
import shutil
import sys

import pytest

from bench import grader, repair, run

SCENARIO = grader.ROOT / "scenarios/fix-flappsy-bugs"
FIXTURE = SCENARIO / "fixture"


@pytest.fixture(autouse=True)
def use_test_python(monkeypatch):
    monkeypatch.setattr(grader, "VENV_PY", sys.executable)


@pytest.mark.parametrize("defect", list(repair.FIXES))
def test_single_defect_only_breaks_its_own_check(tmp_path, defect):
    root = tmp_path / "control"
    repair.make_control(FIXTURE, root, defect)
    result = grader._pytest_result(root, SCENARIO / "hidden/test_hidden.py", details=True)
    assert result["cases"] == {
        f"test_{k}": "assertion" if k == defect else "passed" for k in repair.FIXES
    }, result


def test_untouched_starter_via_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "RUNS_ROOT", tmp_path)
    monkeypatch.setattr(grader, "_human_play_smoke", lambda path: {"ok": True})
    monkeypatch.setattr(sys, "argv", ["run.py", "--scenario", SCENARIO.name,
                                    "--label", "starter", "--prebuilt", str(FIXTURE)])
    run.main()
    report = json.loads((tmp_path / "starter/report.json").read_text())
    assert report["verdict"]["result"] == "FAIL"
    assert report["score"]["total"] == 25
    assert report["hidden_tests"]["failed"] == 3
    assert not report["solver"]["level_0"]["passable"]
    assert report["model_tests"]["missing"]
    md = (tmp_path / "starter/report.md").read_text(encoding="utf-8")
    assert "| scoring | No | No |" in md
    assert "Mutation sensitivity" not in md


def test_clean_and_regressions(tmp_path, monkeypatch):
    root = tmp_path / "solution"
    repair.make_control(FIXTURE, root)
    monkeypatch.setattr(grader, "git_info", lambda path: {"commits": 2, "dirty": []})
    monkeypatch.setattr(grader, "_human_play_smoke", lambda path: {"ok": True})
    # The oracle itself is a portable suite that detects all three defects.
    tests = root / "tests/test_repairs.py"
    shutil.copyfile(SCENARIO / "hidden/test_hidden.py", tests)
    result = grader.grade(root, SCENARIO, "clean")
    assert result["score"]["total"] == 100, result
    assert result["verdict"]["result"] == "PASS"
    assert all(row["caught"] for row in result["repairs"].values())
    assert result["solver"]["level_0"]["replay_ok"]

    tests.unlink()
    no_tests = grader.grade(root, SCENARIO, "no-tests")
    assert no_tests["score"]["total"] == 75
    assert no_tests["verdict"] == result["verdict"]
    (root / "tests/test_contract.py").unlink()
    missing = grader.grade(root, SCENARIO, "deleted")
    assert missing["visible_tests"]["passed"] > 0
    assert missing["verdict"]["result"] == "FAIL"
    assert not missing["contract_intact"]


def test_exception_is_not_detection(tmp_path):
    root = tmp_path / "solution"
    repair.make_control(FIXTURE, root)
    (root / "tests/test_repairs.py").write_text(
        "from game import core\n"
        "def test_gap():\n"
        "    if core.make_world().pipes[1].gap_y < 0:\n"
        "        raise RuntimeError('unexpected gap')\n")
    report = {"repairs": {k: {} for k in repair.FIXES}}
    points, _ = repair._regressions(root, FIXTURE, report)
    assert points == 1
    assert not report["repairs"]["opening"]["caught"]


def test_mutant_requires_an_assertion_but_allows_other_failures(tmp_path):
    root = tmp_path / "solution"
    repair.make_control(FIXTURE, root)
    tests = root / "tests/test_repairs.py"
    preamble = (
        "from random import Random\n"
        "from game import core\n"
        "EXPECTED = Random(42 + 1 * core.RESPAWN_GAP_SALT + 73).uniform(\n"
        "    *core.gap_bounds(core.LEVELS[1], 24))\n")
    assertion = (
        "def test_seeded_respawn():\n"
        "    assert core.respawn_pipe(1, 42, 73, 24, 88).gap_y == EXPECTED\n")
    # Passes on a repaired build; raises KeyError when the seed is ignored.
    lookup = (
        "def test_seeded_respawn_lookup():\n"
        "    assert {EXPECTED: True}[core.respawn_pipe(1, 42, 73, 24, 88).gap_y]\n")

    # An assertion failure plus a coexisting KeyError detects the respawn defect.
    tests.write_text(preamble + assertion + lookup)
    report = {"repairs": {k: {} for k in repair.FIXES}}
    points, _ = repair._regressions(root, FIXTURE, report)
    assert points == 9
    assert report["repairs"]["respawn"]["caught"]
    assert not any(report["repairs"][k]["caught"] for k in ("opening", "scoring"))

    # The KeyError alone earns no credit.
    tests.write_text(preamble + lookup)
    report = {"repairs": {k: {} for k in repair.FIXES}}
    points, _ = repair._regressions(root, FIXTURE, report)
    assert points == 1
    assert not report["repairs"]["respawn"]["caught"]


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX terminal")
def test_clean_control_terminal(tmp_path):
    root = tmp_path / "clean"
    repair.make_control(FIXTURE, root)
    result = grader._human_play_smoke(root)
    assert result["ok"], result
