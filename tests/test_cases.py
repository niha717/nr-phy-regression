import json

import pytest
import sionna

from nrqa.audit import measure, run
from nrqa.cases import collect, coverage, read, validate
from nrqa.sweep import sweep

SUITE, REJECTED = collect()


@pytest.mark.parametrize("case", SUITE, ids=lambda row: row["id"])
def test_tbs_against_reference(case):
    assert sionna.__version__ == "2.2.1", "Run legacy replay separately"
    assert measure(case) == case["expected"], case


def test_proposal_coverage():
    assert not REJECTED
    assert len(SUITE) == 34
    risk = coverage(SUITE)
    assert len(risk["base"]) == 4
    assert risk["all"] == risk["total"]
    assert len(risk["total"]) == 14


def test_model_input_rejections(tmp_path):
    item = {"kind": "unit", "n_info": 4184, "rate_x1024": 512, "reason": "check"}
    batch = [
        item,
        {**item, "expected": 4096},
        {**item, "n_info": 4184.25},
        {**item, "n_info": 4184.25},
        {**item, "n_info": 4184.000001},
    ]
    path = tmp_path / "input.json"
    path.write_text(json.dumps(batch))
    report = run(path)
    assert report["accepted"] == 1 and report["generated"] == 5
    assert [r["position"] for r in report["rejected"]] == [1, 2, 4, 5]
    assert len(report["cases"]) == 11
    path.write_text("{}")
    with pytest.raises(ValueError):
        read(path)


@pytest.mark.parametrize("bad", [None, {}, {"kind": "unknown"}, {"kind": []}])
def test_bad_schema(bad):
    with pytest.raises(ValueError):
        validate(bad)


@pytest.mark.parametrize(
    "key,value",
    [
        ("n_info", True),
        ("n_info", 23),
        ("n_info", float("inf")),
        ("rate_x1024", 99),
        ("rate_x1024", 949),
        ("rate_x1024", False),
        ("reason", ""),
        ("reason", "a" * 201),
    ],
)
def test_bad_unit(key, value):
    with pytest.raises(ValueError):
        validate({"kind": "unit", "n_info": 24, "rate_x1024": 512, "reason": "test", key: value})


@pytest.mark.parametrize(
    "key,value", [("dmrs_re", 13), ("prbs", 101), ("prbs", True), ("mcs_index", 29)]
)
def test_bad_pusch(key, value):
    with pytest.raises(ValueError):
        validate(
            {"kind": "pusch", "prbs": 4, "dmrs_re": 12, "mcs_index": 0, "reason": "test", key: value}
        )


@pytest.mark.parametrize(
    "attribute,value",
    [
        ("tb.mcs_index", -1),
        ("tb.mcs_index", 29),
        ("carrier.n_size_grid", 0),
        ("carrier.n_size_grid", 276),
    ],
)
def test_sionna_rejects_bad_config(attribute, value):
    from sionna.phy.nr import PUSCHConfig

    parent, field = attribute.split(".")
    with pytest.raises(ValueError):
        setattr(getattr(PUSCHConfig(), parent), field, value)


def test_grid(tmp_path):
    assert sweep(tmp_path, 1)
    assert len((tmp_path / "grid.csv").read_text().splitlines()) == 88
    with pytest.raises(ValueError):
        sweep(tmp_path, 0)


def test_version_gates(tmp_path, monkeypatch):
    import sys

    from nrqa import audit

    report = {
        "sionna": "2.1.0",
        "cases": [
            {"id": "U05", "actual": 4096, "passed": False},
            {"id": "P02", "actual": 4864, "passed": False},
        ],
    }
    monkeypatch.setattr(audit, "run", lambda _: report)
    args = ["audit", "--output", str(tmp_path / "run.json")]
    monkeypatch.setattr(sys, "argv", args + ["--legacy"])
    assert audit.main() == 0
    report["sionna"] = "2.2.1"
    assert audit.main() == 1
    monkeypatch.setattr(sys, "argv", args)
    assert audit.main() == 1
    report["cases"] = [{"id": "U05", "actual": 4224, "passed": True}]
    assert audit.main() == 0
