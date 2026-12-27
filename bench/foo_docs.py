"""Grade a Foo AI rebuilt from its specification.

Each hidden check is one behavior of the console program. The score is the
share of those checks that pass. Git is reported and does not change it.
"""

import hashlib
import os
from pathlib import Path

from bench import grader

HIDDEN_POINTS = 90
PUBLIC_POINTS = 10
HIDDEN_COUNT = 41
PUBLIC_COUNT = 3


def child_env():
    keep = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR",
            "LANG", "LC_ALL", "LC_CTYPE", "TZ"}
    return {k: v for k, v in os.environ.items() if k.upper() in keep}


def _cases(result):
    cases = result.get("cases") or {}
    passed = sum(1 for status in cases.values() if status == "passed")
    return passed, len(cases)


def _fixture_hash(fixture):
    digest = hashlib.sha256()
    for path in sorted(fixture.rglob("*")):
        if path.is_file() and not {"__pycache__", ".pytest_cache"}.intersection(path.parts):
            digest.update(path.relative_to(fixture).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def grade_foo_docs(sandbox, scenario, report):
    report["scenario"] = scenario.name
    report["versions"]["rubric"] = grader._sha(Path(__file__))
    report["versions"]["fixture"] = _fixture_hash(scenario / "fixture")
    report["versions"]["hidden_suite"] = grader._sha(scenario / "hidden" / "test_hidden.py")
    report["trace"] = None
    public = report["visible_tests"] = grader._pytest_result(
        sandbox, scenario / "fixture" / "tests" / "test_contract.py", 120, details=True,
        base_env=child_env())
    hidden = report["hidden_tests"] = grader._pytest_result(
        sandbox, scenario / "hidden" / "test_hidden.py", 300, details=True, base_env=child_env())
    hidden_passed, hidden_total = _cases(hidden)
    public_passed, public_total = _cases(public)
    detail = report["foo_docs"] = {
        "hidden": {"passed": hidden_passed, "total": hidden_total,
                   "failed": sorted(name for name, status in (hidden.get("cases") or {}).items()
                                    if status != "passed")},
        "public": {"passed": public_passed, "total": public_total},
    }
    hidden_score = round(HIDDEN_POINTS * hidden_passed / max(hidden_total, HIDDEN_COUNT), 2)
    public_ok = public_passed == public_total == PUBLIC_COUNT and public.get("exit") == 0
    public_score = PUBLIC_POINTS if public_ok else 0
    report["score"] = {"components": {"hidden": hidden_score, "public": public_score},
                       "total": round(hidden_score + public_score, 2)}
    reasons = []
    if hidden.get("exit") == -1:
        reasons.append("Hidden checks exceeded 300 seconds")
    elif hidden.get("exit") != 0 and not (hidden.get("exit") == 1 and detail["hidden"]["failed"]):
        reasons.append(f"Hidden pytest exited with {hidden.get('exit')}")
    if hidden_total != HIDDEN_COUNT:
        reasons.append(f"Expected {HIDDEN_COUNT} hidden checks, received {hidden_total}")
    reasons.extend(f"Failed check: {name}" for name in detail["hidden"]["failed"])
    if public_score != PUBLIC_POINTS:
        reasons.append("Public examples failed")
    report["verdict"] = {"result": "FAIL" if reasons else "PASS", "reasons": reasons}
    report["foo_live"] = {"status": "NOT RUN", "reason": "Live verification disabled"}
    return report


def render_results(report):
    detail = report["foo_docs"]
    lines = ["## Foo AI from docs", "",
             f"- Hidden checks: {detail['hidden']['passed']}/{detail['hidden']['total']}",
             f"- Public examples: {detail['public']['passed']}/{detail['public']['total']}"]
    if detail["hidden"]["failed"]:
        lines += ["", "Failed checks:", *[f"- {name}" for name in detail["hidden"]["failed"]]]
    live = report["foo_live"]
    lines += ["", "### Live verification (unscored)", "", f"**{live['status']}** — {live['reason']}"]
    if "requests" in live:
        lines.append(f"- Provider requests: {live['requests']}")
    return lines + [""]
