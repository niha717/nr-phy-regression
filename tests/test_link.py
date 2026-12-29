"""Small deterministic checks plus a real end-to-end CPU link smoke test."""

import json

import pytest

from nrqa import link


def test_wilson_limits():
    assert link.wilson95(0, 16) == pytest.approx([0, 0.19360768])
    assert link.wilson95(16, 16) == pytest.approx([0.80639232, 1])
    assert link.wilson95(5, 10) == pytest.approx([0.23659309, 0.76340691])
    for counts in [(3, 2), (-1, 2), (0, 0)]:
        with pytest.raises(ValueError):
            link.wilson95(*counts)


def test_gate_rejects_dead_link_and_bypassed_channel():
    def point(db, errors, ber):
        return {"mcs": 6, "ebno_db": db, "bler_ci95": link.wilson95(errors, 16), "ber": ber}

    low, high = point(-4, 16, 0.27), point(20, 0, 0)
    assert link.check_curve([low, high])["passed"]
    assert not link.check_curve([point(-4, 0, 0), high])["passed"]
    assert not link.check_curve([low, point(20, 16, 0.27)])["passed"]
    with pytest.raises(ValueError, match="endpoint"):
        link.check_curve([point(0, 16, 0.2), high])


def test_cli_fails_closed_and_writes_evidence(monkeypatch, tmp_path):
    report = {"passed": False, "points": [], "checks": [], "device_name": "test", "elapsed_s": 0}
    monkeypatch.setattr(link, "simulate", lambda *args: report)
    monkeypatch.setattr(link, "plot", lambda *args: None)
    assert link.main(["--output", str(tmp_path)]) == 1
    assert json.loads((tmp_path / "results.json").read_text(encoding="utf-8")) == report


def test_bler_comparison_tolerates_noise_and_flags_large_loss():
    def fixture(errors):
        row = {
            "mcs": 6,
            "ebno_db": 4,
            "qm": 2,
            "tbs": 552,
            "target_rate": 449 / 1024,
            "blocks": 256,
            "block_errors": errors,
        }
        return {
            "passed": True,
            "seed": 1,
            "sionna": "fixture",
            "points": [row],
            "channel": "AWGN",
            "domain": "frequency",
            "prbs": 4,
            "layers": 1,
            "mcs_table": 1,
        }

    ref = fixture(0)
    assert link.compare_bler(fixture(2), ref)["passed"]
    regression = link.compare_bler(fixture(100), ref)
    assert not regression["passed"]
    assert regression["failures"][0]["min_increase"] > 0.02
    assert link.compare_bler(fixture(0), fixture(256))["passed"]
    with pytest.raises(ValueError, match="block counts"):
        link.compare_bler(fixture(257), ref)
    with pytest.raises(ValueError, match="Incompatible"):
        link.compare_bler(fixture(0), {**ref, "prbs": 5})
    with pytest.raises(ValueError, match="controls"):
        link.compare_bler(fixture(0), {**ref, "passed": False})


def test_cpu_pusch_smoke(tmp_path):
    import torch
    from sionna.phy import config

    before = config.seed, config.device, config.precision, torch.get_num_threads()
    state = torch.random.get_rng_state()
    explicit = config.torch_rng("cpu").get_state()
    assert link.main(["--quick", "--device", "cpu", "--output", str(tmp_path)]) == 0
    assert before == (config.seed, config.device, config.precision, torch.get_num_threads())
    assert torch.equal(state, torch.random.get_rng_state())
    assert torch.equal(explicit, config.torch_rng("cpu").get_state())
    report = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert (tmp_path / "curves.png").read_bytes().startswith(b"\x89PNG")
    assert report["passed"] and report["device"] == "cpu"
    points = report["points"]
    assert len(points) == len(link.MCS) * len(link.QUICK_DB)
    assert len({p["seed"] for p in points}) == len(points)
    assert {p["qm"] for p in points} == {2, 4, 6}
    for p in points:
        assert p["bits"] == p["tbs"] * p["blocks"] > 0
        assert 0 <= p["block_errors"] <= p["bit_errors"] <= p["bits"]
        assert p["bit_errors"] / p["bits"] == p["ber"]
        assert p["block_errors"] / p["blocks"] == p["bler"]
        assert p["bler_ci95"][0] <= p["bler"] <= p["bler_ci95"][1]
