"""Test dispatch commands, environment and timeouts without a live model."""

import inspect
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from bench import dispatcher
from bench.dispatcher import clean_env, dispatch_jcode, dispatch_opencode


def test_timeout_keeps_partial_streams(tmp_path):
    script = (
        "import os, time\n"
        "os.write(1, b'partial\\xe2')\n"
        "os.write(2, b'diagnostic')\n"
        "time.sleep(10)\n"
    )
    result = dispatcher._run([sys.executable, "-c", script], tmp_path, 1, encoding="utf-8")
    assert result["stdout"] == "partial\ufffd"
    assert result["stderr"] == "diagnostic\nTIMEOUT 1s"
    assert result["exit"] == -1
    assert result["timed_out"]


@pytest.mark.parametrize("completed", [0, 1])
def test_timeout_stops_nudges(tmp_path, monkeypatch, completed):
    def fake_run(cmd, **kwargs):
        if completed and "-s" not in cmd:
            return SimpleNamespace(returncode=0, stdout='{"sessionID":"s"}\n', stderr="")
        raise subprocess.TimeoutExpired(cmd, 5, output=b'{"sessionID":"s"}\n')

    monkeypatch.setattr(dispatcher.subprocess, "run", fake_run)
    monkeypatch.setattr(dispatcher, "_find_binary", lambda *a: "opencode")
    prompt = tmp_path / "prompt.md"
    prompt.write_text("task")
    result = dispatch_opencode(tmp_path, prompt, "provider/model", timeout=5)
    assert result["nudges"] == completed
    assert result["timed_out"]
    assert result["stdout"].count("sessionID") == completed + 1
    assert result["stderr"] == "TIMEOUT 5s"


def test_clean_env_strips_hermes(monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_KEY", "leak")
    env = clean_env()
    assert "HERMES_SESSION_KEY" not in env
    assert env["PATH"] == os.environ["PATH"]
    assert env.get("HOME") == os.environ.get("HOME")


def test_opencode_cmd_shape():
    src = inspect.getsource(dispatcher)
    for tok in ("--format", "json", "-m", "--agent", "build", "--dir",
                "TASK.md", "Read TASK.md", "-s", "JOB COMPLETE"):
        assert tok in src, f"missing {tok!r}"


def test_extract_session_id_from_ndjson():
    out = ('{"type":"step_start","sessionID":"ses_abc123"}\n'
           '{"type":"text","sessionID":"ses_abc123","part":{"text":"hi"}}\n')
    assert dispatcher._extract_session_id(out) == "ses_abc123"


def test_extract_session_id_none_when_empty():
    assert dispatcher._extract_session_id("") is None
    assert dispatcher._extract_session_id("not json at all") is None


def test_has_job_complete():
    # strict: JOB COMPLETE must be the LAST non-empty line of the final
    # assistant text part (NDJSON shape)
    ok = ('{"type":"text","sessionID":"s1",'
          '"part":{"text":"all done\\nJOB COMPLETE"}}\n')
    assert dispatcher._has_job_complete(ok)
    # substring in the middle / planning mention does NOT count
    mid = ('{"type":"text","sessionID":"s1",'
           '"part":{"text":"I will say JOB COMPLETE when done"}}\n')
    assert not dispatcher._has_job_complete(mid)
    # prompt echo (tool output, not a text part) does NOT count
    echo = ('{"type":"tool","sessionID":"s1",'
            '"part":{"state":{"output":"... JOB COMPLETE ..."}}}\n')
    assert not dispatcher._has_job_complete(echo)
    assert not dispatcher._has_job_complete("")
    assert not dispatcher._has_job_complete("... JOB COMPLETE ...")


def test_nudge_loop_continues_session(monkeypatch, tmp_path):
    """dispatch_opencode must re-open the SAME session until JOB COMPLETE."""
    calls = []

    def fake_run(cmd, cwd, timeout):
        calls.append(cmd)
        if len(calls) == 1:
            return {"exit": 0,
                    "stdout": '{"type":"step_start","sessionID":"ses_nudge1"}\n'
                              '{"type":"text","sessionID":"ses_nudge1",'
                              '"part":{"text":"still working"}}\n',
                    "stderr": ""}
        return {"exit": 0,
                "stdout": '{"type":"text","sessionID":"ses_nudge1",'
                          '"part":{"text":"done now\\nJOB COMPLETE"}}\n',
                "stderr": ""}

    monkeypatch.setattr(dispatcher, "_run", fake_run)
    monkeypatch.setattr(dispatcher, "_find_binary", lambda *a: "opencode")
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    prompt = tmp_path / "prompt.md"
    prompt.write_text("# task\n")
    res = dispatch_opencode(sandbox, prompt, "TESTPROVIDER/model", max_nudges=5)
    assert res["nudges"] == 1
    assert "JOB COMPLETE" in res["stdout"]
    # second call must carry -s <session_id>
    assert "-s" in calls[1] and "ses_nudge1" in calls[1]


def test_nudge_loop_stops_at_max(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, cwd, timeout):
        calls.append(cmd)
        return {"exit": 0,
                "stdout": '{"type":"step_start","sessionID":"ses_nudge2"}\n'
                          '{"type":"text","sessionID":"ses_nudge2",'
                          '"part":{"text":"never finishing"}}\n',
                "stderr": ""}

    monkeypatch.setattr(dispatcher, "_run", fake_run)
    monkeypatch.setattr(dispatcher, "_find_binary", lambda *a: "opencode")
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    prompt = tmp_path / "prompt.md"
    prompt.write_text("# task\n")
    res = dispatch_opencode(sandbox, prompt, "TESTPROVIDER/model", max_nudges=3)
    assert res["nudges"] == 3
    assert len(calls) == 4  # 1 initial + 3 nudges


def test_jcode_fallback_has_no_selfdev():
    assert "--no-selfdev" in inspect.getsource(dispatch_jcode)


@pytest.mark.parametrize("provider, model", [("bench", "org/custom"), (None, None)])
def test_dispatch_foo_ai(monkeypatch, tmp_path, provider, model):
    binary = tmp_path / "foo-ai"
    binary.touch()
    monkeypatch.setenv("FOO_AI_BIN", str(binary))
    monkeypatch.setenv("FOO_AI_MODEL", "env-model")
    monkeypatch.setenv("HERMES_SESSION_KEY", "parent-session")
    monkeypatch.chdir(tmp_path)
    sandbox = tmp_path / "sandbox space"
    sandbox.mkdir()
    (sandbox / ".gitignore").write_bytes(b"/existing/")
    prompt = tmp_path / "prompt.md"
    prompt.write_bytes(b"# task\n")
    launch = tmp_path / "launch config.toml"
    launch.touch()

    def fake_run(cmd, **kwargs):
        assert cmd == [str(binary), "--workspace", str(sandbox), "--yes", "--no-notify",
                       "--no-show-thinking", "--no-verbose",
                       *(["--provider", provider] if provider else []),
                       "--launch", str(launch),
                       "Read TASK.md in this directory and follow its instructions. Work in this directory."]
        assert kwargs["cwd"] == str(sandbox)
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["timeout"] == 11
        assert kwargs["encoding"] == "utf-8"
        assert kwargs["env"]["PYTHONIOENCODING"] == "utf-8"
        assert kwargs["env"]["FOO_AI_MODEL"] == (model or "env-model")
        assert "HERMES_SESSION_KEY" not in kwargs["env"]
        assert (sandbox / "TASK.md").read_bytes() == prompt.read_bytes()
        assert (sandbox / ".gitignore").read_bytes() == b"/existing/\n/.foo-ai/\n"
        return SimpleNamespace(returncode=0, stdout="Foo AI · selected · model-id\n",
                               stderr="")

    monkeypatch.setattr(dispatcher.subprocess, "run", fake_run)
    result = dispatcher.dispatch_foo_ai(sandbox, prompt, provider, model, timeout=11,
                                        launch=Path(launch.name))
    assert result == {"exit": 0, "stdout": "Foo AI · selected · model-id\n", "stderr": "",
                      "provider": "selected", "model": "model-id"}
    assert os.environ["FOO_AI_MODEL"] == "env-model"


def test_find_binary_env_override(monkeypatch, tmp_path):
    fake = tmp_path / "opencode"
    fake.write_text("#!/bin/sh\necho fake\n")
    fake.chmod(0o755)
    monkeypatch.setenv("OPENCODE_BIN", str(fake))
    assert dispatcher._find_binary("opencode", "OPENCODE_BIN") == str(fake)


def test_find_binary_path_lookup(monkeypatch, tmp_path):
    fake = tmp_path / ("jcode.exe" if os.name == "nt" else "jcode")
    fake.write_text("#!/bin/sh\necho fake\n")
    fake.chmod(0o755)
    monkeypatch.delenv("JCODE_BIN", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert Path(dispatcher._find_binary("jcode", "JCODE_BIN")) == fake


def test_find_binary_missing_raises_clear_error(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENCODE_BIN", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))  # empty dir: nothing on PATH
    try:
        dispatcher._find_binary("opencode", "OPENCODE_BIN")
        assert False, "expected RuntimeError"
    except RuntimeError as e:
        msg = str(e)
        assert "not found" in msg
        assert "does not install" in msg or "does not install" in msg.lower()
        assert "OPENCODE_BIN" in msg
