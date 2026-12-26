"""Run the real reference and planted defects through the outer evaluator."""
import json
import shutil
import subprocess
import sys

from bench import grader, run
from bench.dragonscale_docs import CONTROLS, fixture_hash

SCENARIO = grader.ROOT / "scenarios/dragonscale-from-docs"


def control(tmp_path):
    project = tmp_path / "candidate"
    shutil.copytree(SCENARIO / "fixture", project)
    shutil.copytree(SCENARIO / "hidden/reference", project, dirs_exist_ok=True)
    return project


def test_reference_end_to_end(tmp_path, monkeypatch):
    project = control(tmp_path)

    def git(*args):
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=project, check=True)

    git("init", "-q")
    git("add", "bench", "docs", "reference.md")
    git("commit", "-qm", "Implement offline benchmark")
    git("add", ".")
    git("commit", "-qm", "Test usage parsing")
    monkeypatch.setattr(run, "RUNS_ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["run.py", "--scenario", SCENARIO.name,
                                    "--prebuilt", str(project), "--label", "control"])
    run.main()
    report = json.loads((tmp_path / "control/report.json").read_text())
    assert report["score"]["total"] == 100, report["verdict"]
    assert report["verdict"] == {"result": "PASS", "reasons": []}
    assert report["versions"]["fixture"] == fixture_hash(SCENARIO / "fixture")
    assert "Independent controls passed: 19/19" in (tmp_path / "control/report.md").read_text()


def test_faults_are_observed_independently(tmp_path):
    project = control(tmp_path)
    path = project / "bench/run.py"
    source = path.read_text()
    for original, wrong in (
        ('reasons.append("zero")', 'pass'),
        ('detected = after == ids and assertion', 'detected = True'),
        ('code, timed_out = -1, True', 'code, timed_out = -1, False'),
        ('sys.exit("refusing existing label")', 'sys.exit(0)'),
        ('tokens = {"in":', 'tokens = {"in": 1 +'),
        ('prompt=digest(SCENARIO / "prompt.md")', 'prompt="stale"'),
    ):
        assert original in source
        source = source.replace(original, wrong)
    path.write_text(source)
    report = grader.grade(project, SCENARIO, "defects")
    assert report["verdict"]["result"] == "FAIL"
    failed = report["verdict"]["reasons"]
    for reason in ("grading: gate", "tests: error_only", "dispatch: timeout", "cli: refuse",
                   "metrics: counts", "reports: fresh", "repro: inputs"):
        assert reason in failed, failed


def test_empty_submission_cannot_grade_itself(tmp_path):
    (tmp_path / "report.json").write_text('{"score":{"total":100}}')
    report = grader.grade(tmp_path, SCENARIO, "empty")
    assert report["score"]["total"] == 0
    assert report["verdict"]["result"] == "FAIL"
    assert len(CONTROLS) == 7


def test_worked_examples_match_reference(tmp_path, monkeypatch):
    project = control(tmp_path)
    monkeypatch.setenv("DRAGONSCALE_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("FOO_AI_BIN", str(project / "examples/foo-ai"))
    monkeypatch.setenv("DEMO_STALL", "1")
    for label, args in [("good", ["--prebuilt", "examples/good"]),
                        ("interrupted", ["--runner", "foo-ai", "--timeout", "1"])]:
        subprocess.run([sys.executable, "-BS", "-m", "bench.run", "--scenario", "increment",
                        "--label", label, *args], cwd=project, check=True, timeout=12)
        example = project / "examples/logs" / label
        actual = tmp_path / "runs" / label
        for path in example.iterdir():
            if path.name == "report.json":
                expected = json.loads(path.read_text())
                observed = json.loads((actual / path.name).read_text())
                for key in ("timestamp", "timing"):
                    expected.pop(key)
                    observed.pop(key)
                assert expected == observed
            else:
                assert path.read_bytes() == (actual / path.name).read_bytes()
