import json
from io import BytesIO
from types import SimpleNamespace

import pytest

from nrqa import assistant
from nrqa.cases import DATA, read
from nrqa.trace import trace


def test_proposals_and_prompt(tmp_path):
    out = tmp_path / "ai.json"
    assistant.main(["propose", "--output", str(out)])
    assert read(out) == read(DATA / "proposals.json")
    with pytest.raises(SystemExit):
        assistant.main(["propose", "--output", str(out)])
    text = tmp_path / "prompt.txt"
    assistant.main(["propose", "--prompt-only", "--output", str(text)])
    assert "3824" in text.read_text(encoding="utf-8")


def test_triage(tmp_path):
    old, new, target = [tmp_path / n for n in ["old", "new", "triage"]]
    failed = {"id": "U05", "kind": "unit", "inputs": {"n_info": 4184}, "actual": 4096, "expected": 4224}
    for path, v, row in [(old, "2.1.0", failed), (new, "2.2.1", dict(failed, actual=4224))]:
        path.write_text(json.dumps({"sionna": v, "cases": [row]}))
    item = read(DATA / "triage.json")[0]
    with pytest.raises(ValueError):
        assistant.check_triage([], old, new)
    with pytest.raises(ValueError):
        assistant.check_triage([{"id": "U05"}], old, new)
    source = tmp_path / "source"
    source.write_text(json.dumps([item]))
    assistant.main(
        ["triage", "--old", str(old), "--new", str(new), "--input", str(source), "--output", str(target)]
    )
    assert read(target) == [item]
    new.write_text(json.dumps({"cases": []}))
    with pytest.raises(ValueError, match="IDs"):
        assistant.prompt("triage", old, new)


def test_transport(monkeypatch, tmp_path):
    def respond(request, timeout):
        assert request.get_header("Authorization") == "Bearer dummy"
        assert json.loads(request.data)["model"] == "demo"
        reply = json.dumps(read(DATA / "proposals.json"))
        return BytesIO(json.dumps({"choices": [{"message": {"content": reply}}]}).encode())

    monkeypatch.setenv("NRQA_API_KEY", "dummy")
    monkeypatch.setattr(assistant, "build_opener", lambda *_: SimpleNamespace(open=respond))
    with pytest.raises(ValueError):
        assistant.complete("x", "http://example.com", "demo")
    out = tmp_path / "out.json"
    assistant.main(
        [
            "propose",
            "--endpoint",
            "http://localhost:8080/v1/chat/completions",
            "--model",
            "demo",
            "--output",
            str(out),
        ]
    )
    assert len(read(out)) == 24


def test_trace():
    result = trace()
    assert result["sionna"] == "2.2.1"
    assert all(r["tbs"] == r["expected"] for r in result["controls"] + result["pusch"])
    assert [p["reference_re_per_prb"] for p in result["pusch"]] == [156, 156, 144]
