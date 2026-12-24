"""Controls for the foo-from-docs grader. The reference program is optional."""

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from bench import grader, run

SCENARIO = grader.ROOT / "scenarios/foo-from-docs"
REFERENCE = Path(os.environ.get("FOO_AI_SOURCE", grader.ROOT.parent / "foo-ai"))


def test_fixture_has_the_specification():
    docs = SCENARIO / "fixture" / "docs"
    for name in ("README.md", "agent-loop.md", "tools.md", "session.md", "provider.md",
                 "skills.md", "mcp.md", "context.md", "package.md"):
        assert (docs / name).is_file(), name
    assert (SCENARIO / "fixture" / "skills" / "review" / "SKILL.md").is_file()
    assert "JOB COMPLETE" in (SCENARIO / "prompt.md").read_text(encoding="utf-8")
    for excluded in ("gui.md", "notification.md", "channel.md"):
        assert not (docs / excluded).exists()
        assert all(excluded not in doc.read_text(encoding="utf-8") for doc in docs.glob("*.md"))


def test_empty_project_fails(tmp_path, monkeypatch):
    project = tmp_path / "empty"
    shutil.copytree(SCENARIO / "fixture", project)
    monkeypatch.setattr(run, "RUNS_ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["run.py", "--scenario", SCENARIO.name,
                                    "--label", "empty", "--prebuilt", str(project)])
    run.main()
    report = json.loads((tmp_path / "empty" / "report.json").read_text())
    assert report["verdict"]["result"] == "FAIL"
    assert report["score"]["total"] < 100
    assert report["foo_docs"]["hidden"]["passed"] < report["foo_docs"]["hidden"]["total"]
    text = (tmp_path / "empty" / "report.md").read_text(encoding="utf-8")
    assert "## Foo AI from docs" in text
    assert "## Human-play" not in text


@pytest.mark.skipif(not (REFERENCE / "foo_ai" / "__main__.py").is_file(),
                    reason="reference Foo AI checkout not found")
def test_reference_program_passes(tmp_path):
    sandbox = tmp_path / "reference"
    shutil.copytree(REFERENCE / "foo_ai", sandbox / "foo_ai",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    report = grader.grade(sandbox, SCENARIO, "reference")
    failed = report["foo_docs"]["hidden"]["failed"]
    assert failed == [], failed
    assert report["visible_tests"]["failed"] == 0
    assert report["visible_tests"]["errors"] == 0
    assert report["score"]["total"] == 100
    assert report["verdict"]["result"] == "PASS"


@pytest.mark.parametrize("count,exit_code", [(1, 0), (41, 2)])
def test_incomplete_or_interrupted_hidden_suite_fails(monkeypatch, tmp_path, count, exit_code):
    from bench import foo_docs

    def suite(size, code):
        return {"cases": {str(i): "passed" for i in range(size)}, "exit": code}

    results = iter([suite(3, 0), suite(count, exit_code)])
    monkeypatch.setattr(grader, "_pytest_result", lambda *a, **kw: next(results))
    report = foo_docs.grade_foo_docs(tmp_path, SCENARIO, {"versions": {}})
    assert report["verdict"]["result"] == "FAIL"
    if count < foo_docs.HIDDEN_COUNT:
        assert report["score"]["total"] < 100


def test_live_disabled_after_failure(tmp_path):
    from bench.foo_live import verify

    assert verify(tmp_path, "FAIL", {})["status"] == "NOT RUN"


def test_live_provider_selection_and_isolation(tmp_path, monkeypatch):
    from bench.foo_docs import child_env
    from bench.foo_live import load_provider

    config = tmp_path / "foo-ai.toml"
    config.write_text('default_provider = "live"\n[providers.live]\n'
                      'base_url = "https://example.com/v1"\nmodel = "test"\n'
                      'api_key = "test-key"\n[providers.other]\napi = "responses"\n'
                      'base_url = "https://example.com/v1"\nmodel = "other"\n')
    monkeypatch.setenv("FOO_AI_API_KEY", "private")
    monkeypatch.setenv("OPENAI_API_KEY", "private")
    sandbox = tmp_path / "submission"
    assert load_provider(tmp_path, None, sandbox)["model"] == "test"
    assert not {"FOO_AI_API_KEY", "OPENAI_API_KEY"} & child_env().keys()
    with pytest.raises(ValueError):
        load_provider(config, "other", sandbox)
    with pytest.raises(ValueError):
        load_provider(config, None, tmp_path)


def test_live_relay_budget_and_credentials(monkeypatch):
    import http.client
    import threading
    from bench import foo_live

    sent = []

    class Upstream:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, path, body, headers):
            sent.append((path, json.loads(body), headers))

        def getresponse(self):
            class Response(list):
                status = 200
            return Response([b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n',
                             b"data: [DONE]\n"])

        def close(self):
            pass

    monkeypatch.setattr(http.client, "HTTPSConnection", Upstream)
    monkeypatch.setattr(foo_live, "LIMIT", 1)
    provider = {"base_url": "https://example.com/v1", "model": "expected", "api_key": "test-key"}
    with foo_live.Relay(provider) as relay:
        thread = threading.Thread(target=relay.serve_forever, daemon=True)
        thread.start()
        try:
            for status in (200, 429):
                client = http.client.HTTPConnection("127.0.0.1", relay.server_port, timeout=5)
                client.request("POST", "/v1/chat/completions", b'{"model":"other","messages":[]}')
                response = client.getresponse()
                assert response.status == status
                assert b"test-key" not in response.read()
                client.close()
        finally:
            relay.shutdown()
            thread.join()
    assert len(sent) == 1
    path, body, headers = sent[0]
    assert path == "/v1/chat/completions"
    assert body["model"] == "expected"
    assert headers["Authorization"] == "Bearer test-key"


def test_live_independent_cases_reject_broken_converter(tmp_path):
    from bench.foo_docs import child_env
    from bench.foo_live import check_files

    (tmp_path / "test_convert.py").write_text(
        "import unittest\nclass Tests(unittest.TestCase):\n    def test_smoke(self): pass\n")
    converter = tmp_path / "convert.py"
    converter.write_text("print('[]')\n")
    assert check_files(tmp_path, child_env()) == "Converter failed an independent CSV case"
    converter.write_text("import csv, json, sys\nprint(json.dumps(list(csv.DictReader(sys.stdin))))\n")
    assert check_files(tmp_path, child_env()) is None
