"""Exercise the CLI report path without launching a model or a PTY."""

import json
import sys

from bench import dispatcher, grader, run


def test_run_metrics(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "RUNS_ROOT", tmp_path)
    ticks = iter([0, 1, 66, 67, 72, 73])
    monkeypatch.setattr(run, "perf_counter", lambda: next(ticks))
    monkeypatch.setattr(dispatcher, "dispatch_foo_ai", lambda *a, **kw: {
        "model": "test", "provider": "test", "exit": 0, "stdout": "",
        "stderr": "context 1K/1M · usage total 1000 20 · cache 50%",
    })
    monkeypatch.setattr(grader, "grade", lambda *a, **kw: {
        "label": "sample", "timestamp": "t", "seed": 42, "trace": None,
        "verdict": {"reasons": []}, "versions": {}, "git": {}, "solver": {"import_error": "test"},
        "visible_tests": {"missing": True}, "model_tests": {"missing": True},
        "hidden_tests": {"missing": True},
    })
    monkeypatch.setattr(sys, "argv", ["run.py", "--scenario", "flappy-build",
                        "--label", "sample", "--runner", "foo-ai",
                        "--workdir", str(tmp_path / "custom")])
    run.main()
    folder = tmp_path / "sample"
    report = json.loads((folder / "report.json").read_text())
    assert report["timing"] == {"dispatch_seconds": 65, "grading_seconds": 5,
                                "total_seconds": 73}
    assert report["trace"]["total_tokens"] == 1020
    md = (folder / "report.md").read_text(encoding="utf-8")
    assert "Model run: 1m 5.00s" in md
    assert "Grading: 5.00s" in md
    assert "Total elapsed: 1m 13.00s" in md
    assert "1,020 total (1,000 input, 20 output)" in md
