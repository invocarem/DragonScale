"""Exercise the CLI report path without launching a model or a PTY."""

import json
import sys

import pytest

from bench import dispatcher, grader, run


@pytest.mark.parametrize("timed_out", [False, True])
def test_run_metrics(tmp_path, monkeypatch, capsys, timed_out):
    monkeypatch.setattr(run, "RUNS_ROOT", tmp_path)
    ticks = iter([0, 1, 66, 67, 72, 73])
    monkeypatch.setattr(run, "perf_counter", lambda: next(ticks))
    monkeypatch.setattr(dispatcher, "dispatch_foo_ai", lambda *a, **kw: {
        "model": "test", "provider": "test", "exit": -1 if timed_out else 0,
        "timed_out": timed_out, "stdout": "progress",
        "stderr": "context 1K/1M · usage total 1000 20 · cache 50%",
    })
    monkeypatch.setattr(grader, "grade", lambda *a, **kw: {
        "label": "sample", "timestamp": "t", "seed": 42, "trace": None,
        "verdict": {"reasons": []}, "versions": {}, "git": {}, "solver": {"import_error": "test"},
        "visible_tests": {"missing": True}, "model_tests": {"missing": True},
        "hidden_tests": {"missing": True},
    })
    monkeypatch.setattr(sys, "argv", ["run.py", "--scenario", "flappy-build",
                        "--label", "sample", "--runner", "foo-ai", "--timeout", "65",
                        "--workdir", str(tmp_path / "custom")])
    run.main()
    folder = tmp_path / "sample"
    report = json.loads((folder / "report.json").read_text())
    assert report["timing"] == {"dispatch_seconds": 65, "grading_seconds": 5,
                                "total_seconds": 73}
    assert report["trace"]["total_tokens"] == 1020
    md = (folder / "report.md").read_text(encoding="utf-8")
    dispatch = json.loads((folder / "dispatch.json").read_text())
    assert dispatch["timed_out"] is timed_out
    assert dispatch["timeout_seconds"] == 65
    assert report["dispatch"]["timed_out"] is timed_out
    assert report["dispatch"]["timeout_seconds"] == 65
    assert json.loads(capsys.readouterr().out)["timed_out"] is timed_out
    assert ("TIMEOUT" in md) is timed_out
    assert (folder / "dispatch.stdout.log").read_text() == "progress"
    assert "usage total" in (folder / "dispatch.stderr.log").read_text()
    assert "Model run: 1m 5.00s" in md
    assert "Grading: 5.00s" in md
    assert "Total elapsed: 1m 13.00s" in md
    assert "1,020 total (1,000 input, 20 output)" in md
