"""Controls exercise the rendered input, CLI staging and offline grading."""

import json
import shutil
import struct
import sys
import zlib

import pytest

from bench import diagram, dispatcher, grader, run, vision

SCENARIO = grader.ROOT / "scenarios/vision-diagram"


def test_png_and_layouts():
    pixels = set()
    for layout in range(6):
        image = diagram.render(42, layout)
        assert image.startswith(b"\x89PNG\r\n\x1a\n")
        i, tags = 8, []
        while i < len(image):
            length = struct.unpack(">I", image[i:i+4])[0]
            tags.append(image[i+4:i+8])
            if tags[-1] == b"IDAT":
                data = zlib.decompress(image[i+8:i+8+length])
                assert len(data) == (1 + 3 * diagram.WIDTH) * diagram.HEIGHT
                pixels.add(data)
            i += length + 12
        assert tags == [b"IHDR", b"IDAT", b"IEND"]
    assert len(pixels) == 6
    assert diagram.render(42) == diagram.render(42)
    assert diagram.machine(42) != diagram.machine(43)


def test_machine_properties():
    for seed in range(100):
        graph = diagram.machine(seed)
        states = set(graph["states"])
        reached = {graph["initial"]}
        for _ in range(5):
            reached |= {v for k in reached for v in graph["transitions"][k].values()}
        assert reached == states and len(states) == 6
        assert set(graph["accepting"]) < states
        for row in graph["transitions"].values():
            assert set(row) == {"0", "1"} and len(set(row.values())) == 2


@pytest.fixture
def solution(tmp_path, monkeypatch):
    root = tmp_path / "solution"
    shutil.copytree(SCENARIO / "fixture", root)
    (root / "diagram.png").write_bytes(diagram.render(42))
    (root / "receipt.txt").write_text(diagram.receipt(42, 0))
    graph = diagram.machine(42)
    graph["states"].reverse()
    (root / "machine.json").write_text(json.dumps(graph))
    (root / "simulator.py").write_text(
        "def run(machine, word):\n"
        "    node = machine['initial']\n"
        "    for bit in word:\n"
        "        if bit not in '01': raise ValueError(bit)\n"
        "        node = machine['transitions'][node][bit]\n"
        "    return dict(state=node, accepted=node in machine['accepting'])\n")
    shutil.copyfile(root / "tests/test_contract.py", root / "tests/test_simulator.py")
    monkeypatch.setattr(grader, "git_info", lambda path: {"commits": 2, "dirty": []})
    return root


def test_perfect_and_misread_arrow(solution):
    result = grader.grade(solution, SCENARIO, "correct")
    assert result["score"]["total"] == 100, result
    assert result["verdict"]["result"] == "PASS"
    assert "Human-play" not in grader.render_markdown(result)
    graph = diagram.machine(42)
    row = graph["transitions"][graph["initial"]]
    row["0"] = row["1"]
    (solution / "machine.json").write_text(json.dumps(graph))
    result = grader.grade(solution, SCENARIO, "misread")
    assert result["verdict"]["result"] == "FAIL"
    assert result["score"]["components"]["transitions"] == 22
    assert result["score"]["components"]["general_simulation"] == 15
    assert result["score"]["components"]["diagram_simulation"] < 20


def test_invalid_machine_and_bad_receipt(solution):
    (solution / "machine.json").write_text('{"states": [], "states": []}')
    with pytest.raises(ValueError, match="duplicate"):
        vision.read_machine(solution / "machine.json")
    result = grader.grade(solution, SCENARIO, "invalid")
    assert result["score"]["components"]["general_simulation"] == 15
    assert result["score"]["components"]["diagram_simulation"] == 0
    assert result["verdict"]["result"] == "FAIL"
    (solution / "receipt.txt").write_text("wrong")
    result = grader.grade(solution, SCENARIO, "unsupported")
    assert result["score"]["total"] is None
    assert result["verdict"]["result"] == "UNAVAILABLE"


@pytest.mark.parametrize("runner", ["foo-ai", "jcode", "opencode"])
def test_staging_without_image_receipt(tmp_path, monkeypatch, runner):
    monkeypatch.setattr(run, "RUNS_ROOT", tmp_path)
    calls = []

    def fake(cmd, cwd, *args, **kwargs):
        calls.append(cmd)
        assert (cwd / "diagram.png").read_bytes() == diagram.render(71, 3)
        assert not (cwd / "machine.json").exists()
        prompt = (cwd / "TASK.md").read_text() if runner != "jcode" else cmd[-1]
        assert "diagram.png" in prompt
        return {"stdout": "VISION UNAVAILABLE", "stderr": "", "exit": 0}

    monkeypatch.setattr(dispatcher, "_run", fake)
    monkeypatch.setattr(dispatcher, "_find_binary", lambda *args: runner)
    monkeypatch.setattr(sys, "argv", ["run.py", "--scenario", SCENARIO.name,
                                    "--label", "trial", "--runner", runner, "--model", "test",
                                    "--seed", "71", "--layout", "3"])
    run.main()
    assert calls
    report = json.loads((tmp_path / "trial/report.json").read_text())
    assert report["vision"]["runner"] == runner
    assert report["score"]["total"] is None
    md = (tmp_path / "trial/report.md").read_text(encoding="utf-8")
    assert "Score unavailable" in md and "None / 100" not in md
