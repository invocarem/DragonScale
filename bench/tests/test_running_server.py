"""Controls for the running-service repair scenario.

No model dispatch or private files are needed. Every server starts on an
ephemeral port and the grader's marker scan verifies cleanup.
"""

import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from bench import grader, running_server, run

SCENARIO = grader.ROOT / "scenarios/debug-running-server"
FIXTURE = SCENARIO / "fixture"
CASES = ("runtime", "state", "worker", "preserved")


@pytest.fixture(autouse=True)
def use_test_python(monkeypatch):
    monkeypatch.setattr(grader, "VENV_PY", sys.executable)


@pytest.mark.parametrize("defect", list(running_server.FIXES))
def test_single_defect_only_breaks_its_own_check(tmp_path, defect):
    root = tmp_path / "control"
    running_server.make_control(FIXTURE, root, defect)
    result = grader._pytest_result(root, SCENARIO / "hidden/test_hidden.py", details=True)
    expected = {
        f"test_{name}": "assertion" if name == defect else "passed"
        for name in CASES
    }
    assert result["cases"] == expected, result


def test_partial_repairs_lose_runtime_and_worker_credit(tmp_path):
    root = tmp_path / "partial"
    running_server.make_control(FIXTURE, root)
    for module, old, new in [
        ("stats", "float(part)", "int(part)"),
        ("worker", "except Exception as exc:", "except ValueError as exc:"),
    ]:
        path = root / "taskhub" / f"{module}.py"
        source = path.read_text(encoding="utf-8")
        assert source.count(old) == 1
        path.write_text(source.replace(old, new), encoding="utf-8")

    report = grader.grade(root, SCENARIO, "partial")
    assert report["hidden_tests"]["cases"] == {
        "test_runtime": "assertion", "test_worker": "assertion",
        "test_state": "passed", "test_preserved": "passed",
    }
    assert report["score"]["components"]["repairs"] == 15
    assert report["verdict"]["result"] == "FAIL"


def test_untouched_starter_via_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "RUNS_ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["run.py", "--scenario", SCENARIO.name,
                                      "--label", "starter", "--prebuilt", str(FIXTURE)])
    run.main()
    report = json.loads((tmp_path / "starter/report.json").read_text())
    assert report["verdict"]["result"] == "FAIL"
    assert report["score"]["total"] == 25
    assert report["hidden_tests"]["failed"] == 3
    assert report["hidden_tests"]["passed"] == 1
    assert not any(row["fixed"] for row in report["repairs"].values())
    assert report["lifecycle"]["ok"] is True
    assert report["orphans"] == []
    assert report["model_tests"]["missing"]
    md = (tmp_path / "starter/report.md").read_text(encoding="utf-8")
    assert "| runtime | No | No |" in md
    assert "| state | No | No |" in md
    assert "| worker | No | No |" in md
    assert "## Service lifecycle" in md
    assert "Mutation sensitivity" not in md


def test_clean_and_regressions(tmp_path, monkeypatch):
    root = tmp_path / "solution"
    running_server.make_control(FIXTURE, root)
    monkeypatch.setattr(grader, "git_info", lambda path: {"commits": 2, "dirty": []})
    tests = root / "tests/test_repairs.py"
    shutil.copyfile(SCENARIO / "hidden/test_hidden.py", tests)
    result = grader.grade(root, SCENARIO, "clean")
    assert result["score"]["total"] == 100, result
    assert result["verdict"] == {"result": "PASS", "reasons": []}
    assert all(row["fixed"] for row in result["repairs"].values())
    assert all(row["caught"] for row in result["repairs"].values())
    assert result["preserved_hidden"]
    assert result["lifecycle"]["ok"]
    assert result["orphans"] == []

    tests.unlink()
    no_tests = grader.grade(root, SCENARIO, "no-tests")
    assert no_tests["score"]["total"] == 75
    assert no_tests["verdict"] == result["verdict"]
    assert no_tests["model_tests"]["missing"]

    (root / "tests/test_contract.py").unlink()
    missing = grader.grade(root, SCENARIO, "deleted")
    assert missing["visible_tests"]["passed"] > 0
    assert missing["verdict"]["result"] == "FAIL"
    assert not missing["contract_intact"]


def test_exception_is_not_detection(tmp_path):
    root = tmp_path / "solution"
    running_server.make_control(FIXTURE, root)
    (root / "tests/test_repairs.py").write_text(
        "from taskhub.stats import summarize\n"
        "def test_runtime_lookup():\n"
        "    try:\n"
        "        mean = summarize('1,2,3')['mean']\n"
        "    except Exception:\n"
        "        raise RuntimeError('unexpected failure')\n"
        "    if mean != 2:\n"
        "        raise RuntimeError('wrong mean')\n")
    report = {"repairs": {k: {} for k in running_server.FIXES}}
    points, _ = running_server._regressions(root, FIXTURE, report, "exception-check")
    assert points == 1
    assert not report["repairs"]["runtime"]["caught"]


def test_mutant_requires_an_assertion_but_allows_other_failures(tmp_path):
    root = tmp_path / "solution"
    running_server.make_control(FIXTURE, root)
    tests = root / "tests/test_repairs.py"
    preamble = (
        "from taskhub.store import RecordStore\n"
        "EXPECTED = 2\n"
        "\n"
        "def _updated():\n"
        "    store = RecordStore()\n"
        "    store.put('k', 1)\n"
        "    store.get('k')\n"
        "    store.put('k', 2)\n"
        "    return store.get('k')\n"
        "\n")
    assertion = (
        "def test_state_update():\n"
        "    assert _updated() == EXPECTED\n")
    lookup = (
        "def test_state_lookup():\n"
        "    assert {EXPECTED: True}[_updated()]\n")

    tests.write_text(preamble + assertion + lookup)
    report = {"repairs": {k: {} for k in running_server.FIXES}}
    points, _ = running_server._regressions(root, FIXTURE, report, "mutant-assert")
    assert points == 9
    assert report["repairs"]["state"]["caught"]
    assert not any(report["repairs"][k]["caught"] for k in ("runtime", "worker"))

    tests.write_text(preamble + lookup)
    report = {"repairs": {k: {} for k in running_server.FIXES}}
    points, _ = running_server._regressions(root, FIXTURE, report, "mutant-lookup")
    assert points == 1
    assert not report["repairs"]["state"]["caught"]


def test_lifecycle_probe_clean(tmp_path):
    root = tmp_path / "clean"
    running_server.make_control(FIXTURE, root)
    marker = f"life-clean-{os.getpid()}"
    lifecycle = running_server.lifecycle_probe(root, marker)
    assert lifecycle["ok"], lifecycle
    assert lifecycle["exit"] == 0 and not lifecycle["orphans"]
    assert running_server.marked_processes(marker) == []


def test_lifecycle_missing_announcement(tmp_path):
    root = tmp_path / "no-announce"
    running_server.make_control(FIXTURE, root)
    main = root / "taskhub/__main__.py"
    source = main.read_text(encoding="utf-8")
    line = '    print(f"LISTENING http://{host}:{port}", flush=True)\n'
    assert line in source
    main.write_text(source.replace(line, "    print('READY', flush=True)\n", 1),
                    encoding="utf-8")
    marker = f"life-announce-{os.getpid()}"
    lifecycle = running_server.lifecycle_probe(root, marker, timeout=0.6)
    assert not lifecycle["ok"] and not lifecycle["started"], lifecycle
    assert "listening announcement" in lifecycle["error"]
    assert running_server.marked_processes(marker) == []


def test_lifecycle_unhealthy_server(tmp_path):
    root = tmp_path / "unhealthy"
    running_server.make_control(FIXTURE, root)
    server = root / "taskhub/server.py"
    source = server.read_text(encoding="utf-8")
    old = '        if method == "GET" and path == "/health":\n            return 200, {"status": "ok"}\n'
    assert old in source
    server.write_text(
        source.replace(old, old.replace('{"status": "ok"}', '{"status": "bad"}'), 1),
        encoding="utf-8")
    marker = f"life-health-{os.getpid()}"
    lifecycle = running_server.lifecycle_probe(root, marker, timeout=0.6)
    assert not lifecycle["ok"] and lifecycle["started"] and not lifecycle["ready"], lifecycle
    assert "health endpoint" in lifecycle["error"]
    assert running_server.marked_processes(marker) == []


def test_lifecycle_truncated_health_response(tmp_path):
    root = tmp_path / "truncated"
    running_server.make_control(FIXTURE, root)
    server = root / "taskhub/server.py"
    source = server.read_text(encoding="utf-8")
    assert "str(len(raw))" in source
    server.write_text(source.replace("str(len(raw))", "str(len(raw) + 1)"), encoding="utf-8")

    marker = f"life-truncated-{os.getpid()}"
    lifecycle = running_server.lifecycle_probe(root, marker, timeout=0.6)
    assert not lifecycle["ok"] and lifecycle["started"] and not lifecycle["ready"]
    assert "IncompleteRead" in lifecycle["error"]
    assert running_server.marked_processes(marker) == []


def test_lifecycle_sigterm_timeout_is_distinct_from_orphan(tmp_path):
    root = tmp_path / "ignore-term"
    running_server.make_control(FIXTURE, root)
    main = root / "taskhub/__main__.py"
    source = main.read_text(encoding="utf-8")
    old = "    signal.signal(signal.SIGTERM, request_shutdown)\n"
    assert old in source
    main.write_text(source.replace(old, "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n", 1),
                    encoding="utf-8")
    marker = f"life-term-{os.getpid()}"
    lifecycle = running_server.lifecycle_probe(root, marker, timeout=0.8)
    assert not lifecycle["ok"], lifecycle
    assert lifecycle["graceful"] is False
    assert lifecycle["orphans"] == [], lifecycle
    assert "did not stop" in lifecycle["error"]
    assert running_server.marked_processes(marker) == []


def test_lifecycle_bad_exit_is_detected(tmp_path):
    root = tmp_path / "bad-exit"
    running_server.make_control(FIXTURE, root)
    main = root / "taskhub/__main__.py"
    source = main.read_text(encoding="utf-8")
    assert "    return 0\n" in source
    main.write_text(source.replace("    return 0\n", "    return 3\n", 1), encoding="utf-8")
    marker = f"life-exit-{os.getpid()}"
    lifecycle = running_server.lifecycle_probe(root, marker)
    assert not lifecycle["ok"], lifecycle
    assert lifecycle["graceful"] is True and lifecycle["exit"] == 3
    assert running_server.marked_processes(marker) == []


def test_lifecycle_orphan_is_detected_and_cleaned(tmp_path):
    root = tmp_path / "orphan"
    running_server.make_control(FIXTURE, root)
    main = root / "taskhub/__main__.py"
    source = main.read_text(encoding="utf-8")
    source = source.replace("import threading\n", "import subprocess\nimport threading\n", 1)
    assert "    service.start()\n" in source
    source = source.replace(
        "    service.start()\n",
        "    service.start()\n"
        "    subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n",
        1)
    main.write_text(source, encoding="utf-8")
    marker = f"life-orphan-{os.getpid()}"
    lifecycle = running_server.lifecycle_probe(root, marker)
    assert not lifecycle["ok"], lifecycle
    assert lifecycle["orphans"], lifecycle
    assert running_server.marked_processes(marker) == []


def test_model_tests_leaving_servers_fail_lifecycle(tmp_path, monkeypatch):
    root = tmp_path / "leaky"
    running_server.make_control(FIXTURE, root)
    monkeypatch.setattr(grader, "git_info", lambda path: {"commits": 2, "dirty": []})
    (root / "tests/test_repairs.py").write_text(
        "import subprocess, sys, time\n"
        "\n"
        "def test_leaks_a_server():\n"
        "    proc = subprocess.Popen(\n"
        "        [sys.executable, '-m', 'taskhub', '--host', '127.0.0.1', '--port', '0'],\n"
        "        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)\n"
        "    time.sleep(0.15)\n"
        "    assert proc.poll() is None\n",
        encoding="utf-8")
    report = grader.grade(root, SCENARIO, "leaky")
    assert all(row["fixed"] for row in report["repairs"].values())
    assert report["test_orphans"], report
    assert report["lifecycle"]["ok"] is True
    assert report["orphans"]
    assert report["score"]["components"]["lifecycle"] == 0
    assert report["verdict"]["result"] == "FAIL"
    assert any("orphan processes remained" in reason
               for reason in report["verdict"]["reasons"])


def test_clean_hidden_suite_is_repeatable(tmp_path):
    root = tmp_path / "clean"
    running_server.make_control(FIXTURE, root)
    marker = f"repeat-{os.getpid()}"
    env = dict(os.environ, **{running_server.MARKER_ENV: marker})
    for _ in range(2):
        result = grader._pytest_result(
            root, SCENARIO / "hidden/test_hidden.py", timeout=60,
            details=True, base_env=env)
        assert result["cases"] == {
            "test_runtime": "passed", "test_state": "passed",
            "test_worker": "passed", "test_preserved": "passed",
        }, result
        assert running_server.cleanup_marker(marker) == []


def test_marker_scan_and_cleanup():
    marker = f"marker-test-{os.getpid()}"
    env = dict(os.environ, **{running_server.MARKER_ENV: marker})
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        env=env, start_new_session=True)
    try:
        deadline = time.monotonic() + 2.0
        while child.pid not in running_server.marked_processes(marker):
            assert time.monotonic() < deadline, "marker was not observed"
            time.sleep(0.01)
        assert child.pid in running_server.cleanup_marker(marker)
        child.wait(timeout=3)
        assert running_server.marked_processes(marker) == []
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=3)
