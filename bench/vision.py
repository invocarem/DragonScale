"""Grade diagram transcription separately from general simulation."""

import hashlib
import itertools
import json
import random
import sys
import tempfile
from pathlib import Path

from bench import diagram, grader


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate object key")
    return dict(pairs)


def _names(items):
    return (isinstance(items, list) and all(isinstance(s, str) and s for s in items)
            and len(items) == len(set(items)))


def read_machine(path):
    obj = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    if not isinstance(obj, dict) or set(obj) != {"states", "initial", "accepting", "transitions"}:
        raise ValueError("expected the four machine keys")
    if not _names(obj["states"]) or not _names(obj["accepting"]):
        raise ValueError("invalid or duplicate state names")
    states = set(obj["states"])
    if obj["initial"] not in obj["states"] or not set(obj["accepting"]) <= states:
        raise ValueError("unknown initial or accepting state")
    table = obj["transitions"]
    if not isinstance(table, dict) or set(table) != states:
        raise ValueError("expected a transition row for every state")
    for row in table.values():
        if (not isinstance(row, dict) or set(row) != {"0", "1"}
                or any(t not in obj["states"] for t in row.values())):
            raise ValueError("invalid transition")
    return obj


def _expected(graph, word):
    state = graph["initial"]
    for bit in word:
        if bit not in "01":
            return "ValueError"
        state = graph["transitions"][state][bit]
    return {"state": state, "accepted": state in graph["accepting"]}


def _correct(actual, expected):
    if expected == "ValueError":
        return actual == expected
    return actual == expected and type(actual["accepted"]) is bool


def _probe(sandbox, worker, seed, candidate, expected):
    rng = random.Random(f"vision-probe-{seed}")
    words = ["".join(bits) for n in range(7) for bits in itertools.product("01", repeat=n)]
    words += ["".join(rng.choices("01", k=n)) for n in (17, 61, 248, 1000)]
    other = diagram.machine(seed + 1)
    # Include arbitrary state names and machines of different sizes.
    flip = {"states": ["idle", "busy"], "initial": "busy", "accepting": ["busy"],
            "transitions": {"idle": {"0": "busy", "1": "idle"},
                            "busy": {"0": "idle", "1": "busy"}}}
    groups = [(candidate, words), (other, words), (flip, words + ["2", "01x", " 1"])]
    counts = [0, 0, 0]
    error = None
    with tempfile.TemporaryDirectory(prefix="ds_vision_") as tmp:
        source, output = Path(tmp) / "input.json", Path(tmp) / "result.json"
        source.write_text(json.dumps(groups), encoding="utf-8")
        result = grader._run([sys.executable, "-I", "-B", worker, source, output],
                             cwd=sandbox, timeout=15)
        try:
            if result["exit"] != 0:
                raise ValueError(f"simulator worker exit {result['exit']}")
            batches = json.loads(output.read_text(encoding="utf-8"))
            if not isinstance(batches, list) or len(batches) != len(groups):
                raise ValueError("invalid simulator response")
            for i, ((_, inputs), graph, batch) in enumerate(zip(groups, (expected, other, flip), batches)):
                if isinstance(batch, list) and len(batch) == len(inputs):
                    counts[i] = sum(_correct(a, _expected(graph, w)) for a, w in zip(batch, inputs))
        except (OSError, ValueError, RecursionError) as exc:
            error = str(exc)
    return {"diagram": [counts[0], len(words)], "general": [sum(counts[1:]), 2*len(words)+3],
            "error": error}


def _green(result):
    return (result.get("exit") == 0 and bool(result.get("cases"))
            and all(s == "passed" for s in result["cases"].values()))


def grade_vision(sandbox, scenario, report, layout):
    seed = report["seed"]
    image = diagram.render(seed, layout)
    report.update(scenario=scenario.name, trace=None)
    report["versions"].update(renderer=grader._sha(Path(diagram.__file__)),
                              rubric=grader._sha(Path(__file__)),
                              diagram=hashlib.sha256(image).hexdigest())
    detail = report["vision"] = {"layout": layout, "receipt_verified": False}
    try:
        verified = ((sandbox / "diagram.png").read_bytes() == image
                    and (sandbox / "receipt.txt").read_text(encoding="utf-8").strip()
                    == diagram.receipt(seed, layout))
    except (OSError, UnicodeError):
        verified = False
    if not verified:
        report["score"] = {"total": None, "components": {}}
        report["verdict"] = {"result": "UNAVAILABLE",
                             "reasons": ["Missing or mismatched diagram or image receipt"]}
        return report
    detail["receipt_verified"] = True
    expected = diagram.machine(seed)
    reasons = []
    try:
        candidate = read_machine(sandbox / "machine.json")
    except (OSError, ValueError, RecursionError) as exc:
        reasons.append(f"Invalid machine.json: {exc}")
        candidate = None
    graph = candidate or {}
    checks = detail["checks"] = {
        "states": set(graph.get("states", [])) == set(expected["states"]),
        "initial": graph.get("initial") == expected["initial"],
        "accepting": set(graph.get("accepting", [])) == set(expected["accepting"]),
    }
    misses = detail["transition_errors"] = []
    for source, row in expected["transitions"].items():
        for bit, dest in row.items():
            actual = graph.get("transitions", {}).get(source, {}).get(bit)
            if actual != dest:
                misses.append({"from": source, "symbol": bit, "expected": dest, "actual": actual})
    if candidate:
        reasons.extend(f"Incorrect {k}" for k, ok in checks.items() if not ok)
        if misses:
            reasons.append(f"{len(misses)} incorrect transitions")
    probe = detail["simulation"] = _probe(sandbox, scenario / "hidden/test_hidden.py",
                                         seed, candidate, expected)
    if not candidate:
        probe["diagram"][0] = 0
    if probe["error"]:
        reasons.append(probe["error"])
    for key in ("diagram", "general"):
        passed, total = probe[key]
        if passed != total:
            reasons.append(f"{key} simulation: {passed}/{total} passed")
    public = report["visible_tests"] = grader._pytest_result(
        sandbox, scenario / "fixture/tests/test_contract.py", 20, details=True)
    if not _green(public):
        reasons.append("Simulator contract failed")
    tests = sandbox / "tests/test_simulator.py"
    own = report["model_tests"] = (grader._pytest_result(sandbox, tests, 30, details=True)
                                   if tests.is_file() else {"missing": True})
    git = report["git"]
    components = {
        "states": 6 * checks["states"], "initial": 8 * checks["initial"],
        "accepting": 12 * checks["accepting"], "transitions": 2 * (12 - len(misses)),
        "diagram_simulation": round(20 * probe["diagram"][0] / probe["diagram"][1], 2),
        "general_simulation": round(15 * probe["general"][0] / probe["general"][1], 2),
        "api": 5 * _green(public), "own_tests": 5 * _green(own),
        "git": 5 if git["commits"] >= 2 and git["dirty"] == [] else 0,
    }
    report["score"] = {"components": components, "total": round(sum(components.values()), 2)}
    report["verdict"] = {"result": "FAIL" if reasons else "PASS", "reasons": reasons}
    return report


def render_results(report):
    detail = report["vision"]
    lines = ["## Vision diagram", "", f"- Runner: {detail.get('runner', 'offline')}",
             f"- Layout: {detail['layout']}",
             f"- Image receipt verified: {detail['receipt_verified']}"]
    if detail["receipt_verified"]:
        for key in ("diagram", "general"):
            n, total = detail["simulation"][key]
            lines.append(f"- {key.capitalize()} simulation: {n}/{total}")
        if detail["transition_errors"]:
            lines += ["", "| From | Input | Expected |", "|---|---|---|"]
            for row in detail["transition_errors"]:
                lines.append(f"| {row['from']} | {row['symbol']} | {row['expected']} |")
    return lines + [""]
