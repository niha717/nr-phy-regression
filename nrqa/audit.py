"""Replay identical test vectors against one installed version of Sionna."""

import argparse
import json
import platform
import sys
from pathlib import Path

from .cases import DATA, collect, coverage
from .oracle import mcs


def measure(case):
    from sionna.phy.nr import PUSCHConfig
    from sionna.phy.nr.utils import calculate_tb_size

    p = case["inputs"]
    if case["kind"] == "unit":
        result = calculate_tb_size(
            modulation_order=4,
            target_coderate=p["rate_x1024"] / 1024,
            target_tb_size=p["n_info"],
            num_coded_bits=20000,
            return_cw_length=False,
        )
        return int(result[0])
    cfg = PUSCHConfig()
    cfg.carrier.n_size_grid = p["prbs"]
    cfg.tb.mcs_table = 1
    cfg.tb.mcs_index = p["mcs_index"]
    cfg.dmrs.num_cdm_groups_without_data = 1 if p["dmrs_re"] == 6 else 2
    cfg.dmrs.additional_position = int(p["dmrs_re"] == 24)
    cfg.check_config()
    actual_profile = (
        cfg.num_resource_blocks,
        cfg.num_res_per_prb,
        cfg.num_layers,
        int(cfg.tb.num_bits_per_symbol),
        float(cfg.tb.target_coderate) * 1024,
    )
    intended = (p["prbs"], 168 - p["dmrs_re"], 1, *mcs(p["mcs_index"]))
    if actual_profile != intended:
        raise RuntimeError(f"Configuration mismatch: {actual_profile} != {intended}")
    return int(cfg.tb_size)


def run(proposals=DATA / "proposals.json"):
    import sionna
    import torch
    from sionna.phy import config

    config.device = "cpu"
    suite, rejected = collect(proposals)
    for case in suite:
        case["actual"] = measure(case)
        case["passed"] = case["actual"] == case["expected"]
    accepted = sum(c["id"].startswith("A") for c in suite)
    return {
        "sionna": sionna.__version__,
        "torch": torch.__version__,
        "platform": platform.system(),
        "python": platform.python_version(),
        "device": "cpu",
        "cases": suite,
        "coverage": coverage(suite),
        "generated": accepted + len(rejected),
        "accepted": accepted,
        "rejected": rejected,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--proposals", type=Path, default=DATA / "proposals.json")
    parser.add_argument(
        "--legacy", action="store_true", help="Verify the published 2.1.0 failure signature"
    )
    args = parser.parse_args()
    report = run(args.proposals)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    failures = {c["id"]: c["actual"] for c in report["cases"] if not c["passed"]}
    print(f"Sionna {report['sionna']}: {len(report['cases'])} cases, mismatches {failures}")
    if args.legacy:
        # Extra proposals can expose additional failures. Test the fixed baseline exactly.
        baseline = {k: v for k, v in failures.items() if not k.startswith("A")}
        return int(report["sionna"] != "2.1.0" or baseline != {"U05": 4096, "P02": 4864})
    return int(report["sionna"] != "2.2.1" or bool(failures))


if __name__ == "__main__":
    sys.exit(main())
