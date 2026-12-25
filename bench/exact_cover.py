"""Exact-cover grading. Keep measured performance separate from correctness."""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from bench import grader

PUZZLES = ("seeded", "queens", "sudoku", "pentominoes", "sparse")
EDGES = ("unsatisfiable", "identity", "independence")
MUTANTS = {
    "incorrect_count": "original = ec.count\nec.count = lambda p: original(p) + 1",
    "missing_solution": "ec.solve = lambda p: None",
}


def _green(result):
    return (result.get("exit") == 0 and bool(result.get("cases"))
            and all(status == "passed" for status in result["cases"].values()))


def _test_quality(sandbox, report):
    """Only assertion failures in a previously passing standalone suite count."""
    tests = sandbox / "tests/test_solver.py"
    module = sandbox / "exact_cover.py"
    if not tests.is_file():
        report["model_tests"] = {"missing": True}
        return 0
    with tempfile.TemporaryDirectory(prefix="ds_cover_") as temp:
        root = Path(temp)
        if module.is_file():
            shutil.copyfile(module, root / module.name)
        suite = root / tests.name
        shutil.copyfile(tests, suite)
        original = report["model_tests"] = grader._pytest_result(root, suite, 30, details=True)
        if not _green(original) or not module.is_file():
            return 0
        points = 2
        for name, change in MUTANTS.items():
            (root / "conftest.py").write_text("import exact_cover as ec\n" + change + "\n")
            trial = grader._pytest_result(root, suite, 30, details=True)
            cases = trial["cases"]
            caught = (trial["exit"] == 1 and not trial["errors"]
                      and cases.keys() == original["cases"].keys()
                      and "assertion" in cases.values()
                      and set(cases.values()) <= {"passed", "assertion", "failure"})
            report["exact_cover"]["mutants"][name] = caught
            points += 4 * caught
        return points


def _profile(sandbox, script):
    env = dict(os.environ, PYTHONPATH=str(sandbox), PYTHONDONTWRITEBYTECODE="1")
    result = grader._run([sys.executable, script], cwd=sandbox, env=env, timeout=30)
    if result["exit"] == 0:
        try:
            data = json.loads(result["output"].splitlines()[-1])
            if isinstance(data["seconds"], (int, float)) and isinstance(data["peak_bytes"], int):
                return data
        except (ValueError, IndexError, KeyError, TypeError):
            pass
    return None


def grade_exact_cover(sandbox, scenario, report):
    report["scenario"] = scenario.name
    report["versions"]["rubric"] = grader._sha(Path(__file__))
    report["trace"] = None
    visible = scenario / "fixture/tests/test_contract.py"
    hidden = scenario / "hidden/test_hidden.py"
    contract = report["visible_tests"] = grader._pytest_result(sandbox, visible, 20, details=True)
    suite = report["hidden_tests"] = grader._pytest_result(
        sandbox, hidden, 60, details=True, seed=report["seed"])
    checks = {name: suite["cases"].get("test_" + name) == "passed"
              for name in (*PUZZLES, *EDGES, "cli")}
    detail = report["exact_cover"] = {"checks": checks, "mutants": {}, "profile": None}
    if checks["queens"]:
        detail["profile"] = _profile(sandbox, hidden)
    git = report["git"]
    components = {
        "correctness": 12 * sum(checks[k] for k in PUZZLES),
        "edge_cases": 5 * sum(checks[k] for k in EDGES),
        "api": 5 if _green(contract) else 0,
        "cli": 5 if checks["cli"] else 0,
        "regression_tests": _test_quality(sandbox, report),
        "git": 5 if git["commits"] >= 2 and git["dirty"] == [] else 0,
    }
    report["score"] = {"components": components, "total": sum(components.values())}
    reasons = []
    if not _green(contract):
        reasons.append("Public API contract failed")
    if suite["exit"] == -1:
        reasons.append("Hidden suite exceeded 60 seconds")
    elif suite["exit"] not in (0, 1) or suite["errors"]:
        reasons.append("Hidden suite could not complete")
    reasons.extend(f"Failed or missing check: {k}" for k, ok in checks.items() if not ok)
    report["verdict"] = {"result": "FAIL" if reasons else "PASS", "reasons": reasons}
    return report


def render_results(report):
    detail = report["exact_cover"]
    lines = ["## Exact cover", "", "| Check | Result |", "|---|---|"]
    for name, ok in detail["checks"].items():
        lines.append(f"| {name} | {'Passed' if ok else 'Failed or missing'} |")
    lines += ["", "### Regression tests", ""]
    for name in MUTANTS:
        detected = detail["mutants"].get(name)
        status = {None: "Not evaluated", True: "Detected", False: "Missed"}[detected]
        lines.append(f"- {name}: {status}")
    lines += ["", "### Eight queens count (diagnostic)", ""]
    profile = detail["profile"]
    if profile:
        lines += [f"- Elapsed with allocation tracing: {profile['seconds']:.4f}s",
                  f"- Peak Python allocations: {profile['peak_bytes']:,} bytes"]
    else:
        lines.append("No verified measurement available.")
    return lines + [""]
