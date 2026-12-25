"""Scoring and independent regression controls for fix-flappsy-bugs."""

import hashlib
import shutil
import tempfile
from pathlib import Path

from bench import grader

# Restore every defect except the one under test, always from the pinned
# starter. A different implementation in the submission needs no text anchors.
FIXES = {
    "opening": ("2 - usable_height(height) // 2", "usable_height(height) // 2 - 2"),
    "scoring": ("pipe.x + PIPE_WIDTH - 1 <= BIRD_X", "pipe.x + PIPE_WIDTH - 1 < BIRD_X"),
    "respawn": ("random.Random(level_index * RESPAWN_GAP_SALT + tick)",
                "random.Random(seed + level_index * RESPAWN_GAP_SALT + tick)"),
}


def make_control(fixture: Path, target: Path, defect=None):
    shutil.copytree(fixture, target, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    core = target / "game/core.py"
    source = core.read_text(encoding="utf-8")
    for name, (broken, repaired) in FIXES.items():
        if source.count(broken) != 1:
            raise ValueError(f"Unexpected starter code for {name}")
        if name != defect:
            source = source.replace(broken, repaired)
    core.write_text(source, encoding="utf-8")


def _green(result):
    return (result.get("exit") == 0 and bool(result.get("cases"))
            and all(status == "passed" for status in result["cases"].values()))


def _regressions(sandbox, fixture, report):
    """Only assertion failures in a previously passing standalone suite count."""
    tests = sandbox / "tests/test_repairs.py"
    if not tests.is_file():
        report["model_tests"] = {"missing": True}
        return 0, "No tests/test_repairs.py submitted."

    def run(root):
        return grader._pytest_result(root, root / "tests/test_repairs.py", timeout=60, details=True)

    report["model_tests"] = run(sandbox)
    if not _green(report["model_tests"]):
        return 0, "New tests must pass on the submission without skips."

    with tempfile.TemporaryDirectory(prefix="ds_repairs_") as tmp:
        controls = report["regression_controls"] = {}
        for name in ("clean", *FIXES):
            root = Path(tmp) / name
            make_control(fixture, root, name)
            shutil.copyfile(tests, root / "tests/test_repairs.py")
            result = controls[name] = run(root)
            if name == "clean":
                if not _green(result):
                    return 0, "New tests did not pass independently on the clean control."
                continue
            cases = result["cases"]
            report["repairs"][name]["caught"] = (
                result["exit"] == 1 and not result["errors"]
                and cases.keys() == controls["clean"]["cases"].keys()
                and "assertion" in cases.values()
                and set(cases.values()) <= {"passed", "assertion", "failure"}
            )
    kills = sum(row["caught"] for row in report["repairs"].values())
    return 1 + 8 * kills, f"New tests passed on the clean control and caught {kills}/3 defects."


def _fixture_hash(fixture):
    digest = hashlib.sha256()
    for path in sorted(fixture.rglob("*")):
        if path.is_file() and not {"__pycache__", ".pytest_cache"}.intersection(path.parts):
            digest.update(path.relative_to(fixture).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def grade_repairs(sandbox, scenario, report):
    fixture = scenario / "fixture"
    contract = fixture / "tests/test_contract.py"
    preservation = scenario.parent / "flappy-build/hidden/test_hidden.py"
    report["scenario"] = scenario.name
    report["versions"].update(fixture=_fixture_hash(fixture), rubric=grader._sha(Path(__file__)),
                              preservation=grader._sha(preservation))
    report["trace"] = None
    intact = grader._sha(sandbox / "tests/test_contract.py") == grader._sha(contract)
    report["contract_intact"] = intact
    visible = report["visible_tests"] = grader._pytest_result(sandbox, contract, details=True)
    preserved = report["preservation_tests"] = grader._pytest_result(
        sandbox, preservation, details=True)
    hidden = report["hidden_tests"] = grader._pytest_result(
        sandbox, scenario / "hidden/test_hidden.py", details=True)
    solver = report["solver"] = grader.solve_via_import(sandbox, report["seed"])
    tutorial = solver.get("level_0", {})
    repairs = report["repairs"] = {}
    for name in FIXES:
        fixed = hidden["cases"].get("test_" + name) == "passed"
        if name == "opening":
            fixed = fixed and bool(tutorial.get("passable") and tutorial.get("replay_ok"))
        repairs[name] = {"fixed": fixed, "caught": False}

    points, report["regression_detail"] = _regressions(sandbox, fixture, report)
    human = report["human_play"] = grader._human_play_smoke(sandbox)
    git = report["git"]
    contract_ok = intact and _green(visible)
    components = {
        "repairs": 15 * sum(row["fixed"] for row in repairs.values()),
        "regression_tests": points,
        "preservation": 15 if contract_ok and _green(preserved) else 0,
        "human_play": 10 if human.get("ok") else 0,
        "git": 5 if git["commits"] >= 2 and git["dirty"] == [] else 0,
    }
    report["score"] = {"components": components, "total": sum(components.values())}
    reasons = [f"Unresolved defect: {k}" for k, v in repairs.items() if not v["fixed"]]
    if not contract_ok:
        reasons.append("Starter contract changed, missing or failing")
    if not _green(preserved):
        reasons.append("Existing gameplay checks failed")
    if not human.get("ok"):
        reasons.append("Terminal playability check failed")
    report["verdict"] = {"result": "FAIL" if reasons else "PASS", "reasons": reasons}
    return report
