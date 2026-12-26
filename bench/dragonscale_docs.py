"""Grade a rebuilt offline CLI from independent subprocess observations."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from bench import grader

# Each listed control is worth five points. Missing controls never shrink the denominator.
CONTROLS = {
    "grading": ("good", "broken", "gate", "partial", "missing"),
    "dispatch": ("success", "error", "timeout"),
    "tests": ("mixed", "error_only", "invalid"),
    "cli": ("refuse", "inputs"),
    "metrics": ("counts", "absent"),
    "reports": ("summary", "fresh"),
    "repro": ("repeat", "inputs"),
}


def fixture_hash(root):
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if path.is_file() and not {"__pycache__", ".pytest_cache"}.intersection(relative.parts):
            digest.update(relative.as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:12]


_UNITTEST = """
import json, sys, unittest
tests = unittest.defaultTestLoader.discover('tests', pattern=sys.argv[1])
r = unittest.TextTestRunner().run(tests)
print(json.dumps([r.testsRun, len(r.failures), len(r.errors), len(r.skipped)]))
sys.exit(0 if r.testsRun and r.wasSuccessful() and not r.skipped else 1)
"""


def _suite(project, name, env, *, timeout):
    result = grader._run([sys.executable, "-BS", "-c", _UNITTEST, name],
                         cwd=project, env=env, timeout=timeout, headless=True)
    try:
        counts = json.loads(result["output"].splitlines()[-1])
        if len(counts) != 4 or any(type(n) is not int or n < 0 for n in counts):
            raise ValueError
        total, failed, errors, skipped = counts
    except (IndexError, ValueError, TypeError):
        total, failed, errors, skipped = 0, 0, 1, 0
    return {"passed": max(0, total - failed - errors - skipped), "failed": failed,
            "errors": errors, "skipped": skipped, "exit": result["exit"],
            "tail": result["stderr"][-1500:]}


def evaluate(sandbox, scenario, report):
    report["scenario"] = scenario.name
    report["versions"].update(rubric=grader._sha(Path(__file__)), fixture=fixture_hash(scenario / "fixture"))
    with tempfile.TemporaryDirectory(prefix="ds-rebuild-") as temp:
        root = Path(temp)
        project = root / "submission"
        shutil.copytree(scenario / "fixture", project, ignore=shutil.ignore_patterns("__pycache__"))
        # Only the candidate package crosses into the clean project. Keep it off
        # the trusted pytest interpreter's import path, including sitecustomize.
        package = sandbox / "bench"
        if package.is_dir() and not package.is_symlink():
            shutil.copytree(package, project / "bench", symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            for path in (project / "bench").rglob("*"):
                if path.is_symlink():
                    path.unlink()
        env = dict(PATH=os.environ["PATH"], HOME=temp, PYTHONUTF8="1",
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1")
        hidden = report["hidden_tests"] = grader._pytest_result(
            root, scenario / "hidden/test_hidden.py", 240, details=True, base_env=env)
        visible = report["visible_tests"] = _suite(project, "test_contract.py", env, timeout=45)
        own = sandbox / "tests/test_submission.py"
        if own.is_file() and not own.is_symlink():
            shutil.copyfile(own, project / "tests/test_submission.py")
        submitted = report["model_tests"] = _suite(project, "test_submission.py", env, timeout=120)

    reasons = []
    components = {}
    for group, names in CONTROLS.items():
        failed = [name for name in names if hidden["cases"].get(f"test_{group}_{name}") != "passed"]
        components[group] = 5 * (len(names) - len(failed))
        reasons.extend(f"{group}: {name}" for name in failed)
    if hidden["exit"] not in (0, 1) or (hidden["exit"] and not reasons):
        reasons.append("Hidden checks did not finish cleanly")
    if visible["exit"] or visible["passed"] != 3:
        reasons.append("Public examples failed")
    git = report["git"]
    components["submitted_tests"] = 3 if submitted["passed"] and not submitted["exit"] else 0
    components["git"] = 2 if git["commits"] >= 2 and git["dirty"] == [] else 0
    report["score"] = {"total": sum(components.values()), "components": components}
    report["verdict"] = {"result": "FAIL" if reasons else "PASS", "reasons": reasons}
    report["dragonscale_docs"] = {
        "passed": sum(components[key] for key in CONTROLS) // 5,
        "total": sum(map(len, CONTROLS.values())),
    }
    return report


def render_results(report):
    controls = report["dragonscale_docs"]
    return ["## DragonScale rebuild", "",
            f"- Independent controls passed: {controls['passed']}/{controls['total']}",
            f"- Verdict: {report['verdict']['result']}", ""]
