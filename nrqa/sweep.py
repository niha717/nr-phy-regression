"""Exhaust the supported 100 × 29 × 3 PUSCH profile, separately from AI evaluation."""

import argparse
import csv
import json
from itertools import product
from pathlib import Path
from time import perf_counter

from .audit import measure
from .oracle import pusch_tbs


def sweep(output, limit=100):
    import sionna
    import torch
    from sionna.phy import config

    if not 1 <= limit <= 100:
        raise ValueError("PRB limit must be between 1 and 100")
    config.device = "cpu"
    output.mkdir(parents=True, exist_ok=True)
    start = perf_counter()
    bad = []
    with (output / "grid.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["prbs", "mcs_index", "dmrs_re", "expected_bits", "actual_bits"])
        for b, i, d in product(range(1, limit + 1), range(29), (6, 12, 24)):
            p = {"prbs": b, "mcs_index": i, "dmrs_re": d}
            expected = pusch_tbs(**p)
            actual = measure({"inputs": p, "kind": "pusch"})
            writer.writerow([b, i, d, expected, actual])
            if expected != actual:
                bad.append({**p, "actual": actual, "expected": expected})
    total = limit * 29 * 3
    summary = {
        "sionna": sionna.__version__,
        "torch": torch.__version__,
        "total": total,
        "passed": total - len(bad),
        "failures": bad,
        "elapsed_s": round(perf_counter() - start, 3),
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Sionna {sionna.__version__}: {summary['passed']}/{total} match")
    return not bad


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("reports/grid"))
    parser.add_argument("--limit", type=int, default=100, help="Largest PRB count to exercise")
    args = parser.parse_args()
    raise SystemExit(0 if sweep(args.output, args.limit) else 1)
