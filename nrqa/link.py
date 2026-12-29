"""Seeded, single-user 5G NR PUSCH regression over a frequency-domain AWGN link."""

import argparse
import json
import math
import platform
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter

MCS = (6, 14, 20)
SWEEP_DB = (-4, 0, 2, 4, 6, 8, 10, 12, 16, 20)
QUICK_DB = (-4, 6, 20)


def wilson95(errors: int, total: int) -> list[float]:
    """Two-sided Wilson interval for the probability that a transport block fails."""
    if total <= 0 or not 0 <= errors <= total:
        raise ValueError("Expected 0 <= errors <= total and a positive block count")
    z = 1.959963984540054
    p = errors / total
    center = errors + z * z / 2
    half = z * math.sqrt(errors * (1 - p) + z * z / 4)
    scale = total + z * z
    return [
        0.0 if not errors else (center - half) / scale,
        1.0 if errors == total else (center + half) / scale,
    ]


def check_curve(points: list[dict]) -> dict:
    """Use two separated controls. Neighboring noisy points need not be monotone."""
    low, high = points[0], points[-1]
    if low["ebno_db"] != -4 or high["ebno_db"] != 20:
        raise ValueError("Missing endpoint controls")
    failures = []
    if low["bler_ci95"][0] <= 0.5:
        failures.append("Low Eb/N0 does not yield a majority of failed blocks")
    if high["bler_ci95"][1] >= 0.25:
        failures.append("High Eb/N0 BLER upper limit reaches 25%")
    if not low["ber"] > high["ber"]:
        failures.append("BER did not improve between endpoint controls")
    return {"mcs": low["mcs"], "passed": not failures, "failures": failures}


def compare_bler(current: dict, baseline: dict) -> dict:
    """Require convincing evidence of an absolute BLER increase > 2 percentage points."""
    from scipy.stats import beta

    if baseline.get("passed") is not True:
        raise ValueError("Baseline must have passed its controls")
    for key in ("channel", "domain", "prbs", "layers", "mcs_table"):
        if current[key] != baseline[key]:
            raise ValueError(f"Incompatible baseline: {key}")

    def index(report):
        rows = {(p["mcs"], p["ebno_db"]): p for p in report["points"]}
        if not rows or len(rows) != len(report["points"]):
            raise ValueError("Empty or duplicate baseline coordinates")
        for row in rows.values():
            n, k = row["blocks"], row["block_errors"]
            if type(n) is not int or type(k) is not int or n <= 0 or not 0 <= k <= n:
                raise ValueError("Invalid block counts")
        return rows

    runs, refs = index(current), index(baseline)
    if runs.keys() != refs.keys():
        raise ValueError("Baseline requires the same MCS and Eb/N0 grid")
    # Bonferroni over two one-sided Clopper–Pearson bounds per point. This
    # does not require the baseline and candidate random streams to differ.
    alpha = 0.05 / (2 * len(runs))
    tolerance = 0.02
    failures = []
    for (mcs, db), run in runs.items():
        ref = refs[mcs, db]
        if any(run[key] != ref[key] for key in ("qm", "target_rate", "tbs")):
            raise ValueError(f"Incompatible profile: MCS {mcs}, Eb/N0 {db}")
        k, n = run["block_errors"], run["blocks"]
        j, m = ref["block_errors"], ref["blocks"]
        lower = float(beta.ppf(alpha, k, n - k + 1)) if k else 0.0
        upper = float(beta.isf(alpha, j + 1, m - j)) if j < m else 1.0
        if lower - upper > tolerance:
            failures.append(
                {
                    "mcs": mcs,
                    "ebno_db": db,
                    "current_bler": k / n,
                    "baseline_bler": j / m,
                    "min_increase": lower - upper,
                }
            )
    return {
        "passed": not failures,
        "failures": failures,
        "tolerance": tolerance,
        "family_alpha": 0.05,
        "baseline_seed": baseline["seed"],
        "baseline_sionna": baseline["sionna"],
    }


def _profile(mcs, db_grid, blocks, batch_size, seed):
    import torch
    from sionna.phy import config
    from sionna.phy.channel import AWGN
    from sionna.phy.nr import PUSCHConfig, PUSCHReceiver, PUSCHTransmitter
    from sionna.phy.utils import ebnodb2no

    cfg = PUSCHConfig()
    cfg.carrier.n_size_grid = 4
    cfg.tb.mcs_table = 1
    cfg.tb.mcs_index = mcs
    tx = PUSCHTransmitter(cfg)
    channel = AWGN()
    rx = PUSCHReceiver(tx)
    qm, rate = int(cfg.tb.num_bits_per_symbol), float(cfg.tb.target_coderate)
    tbs = int(cfg.tb_size)
    points = []
    for db in db_grid:
        # Independent, stable streams even when testing only a subset of Eb/N0.
        point_seed = seed * 10000 + mcs * 100 + db + 4
        config.seed = point_seed
        noise = ebnodb2no(float(db), qm, rate, tx.resource_grid)
        start = perf_counter()
        bit_errors = block_errors = 0
        for offset in range(0, blocks, batch_size):
            size = min(batch_size, blocks - offset)
            grid, bits = tx(size)
            decoded = rx(channel(grid, noise), noise)
            if decoded.shape != bits.shape or tuple(bits.shape) != (size, 1, tbs):
                raise RuntimeError(f"Expected one {tbs}-bit TB per sample")
            if not torch.all((decoded == 0) | (decoded == 1)).item():
                raise RuntimeError("Receiver returned invalid hard decisions")
            mismatch = (bits != decoded).reshape(size, tbs)
            bit_errors += int(mismatch.sum().item())
            block_errors += int(mismatch.any(dim=1).sum().item())
        points.append(
            {
                "mcs": mcs,
                "qm": qm,
                "target_rate": rate,
                "tbs": tbs,
                "ebno_db": db,
                "noise_variance": float(noise),
                "seed": point_seed,
                "blocks": blocks,
                "bits": blocks * tbs,
                "bit_errors": bit_errors,
                "block_errors": block_errors,
                "ber": bit_errors / (blocks * tbs),
                "bler": block_errors / blocks,
                "bler_ci95": wilson95(block_errors, blocks),
                "elapsed_s": round(perf_counter() - start, 6),
            }
        )
    return points


@contextmanager
def _runtime(device, seed):
    """Restore both explicit Sionna streams and PyTorch default generators."""
    import torch

    devices = list(range(torch.cuda.device_count())) if torch.cuda.is_available() else []
    # Initializing Sionna itself can reseed the default Torch generators.
    with torch.random.fork_rng(devices=devices):
        from sionna.phy import config

        old = config.device, config.precision, config.seed
        threads = torch.get_num_threads()
        py_state = config.py_rng.getstate()
        np_state = config.np_rng.bit_generator.state
        streams = {d: config.torch_rng(d).get_state() for d in config.available_devices}
        try:
            config.device = "cpu" if device == "cpu" else "cuda:0"
            config.precision = "single"
            config.seed = seed
            if device == "cpu":
                torch.set_num_threads(min(4, threads))
            with torch.inference_mode():
                yield
        finally:
            config.device, config.precision, config.seed = old
            config.py_rng.setstate(py_state)
            config.np_rng.bit_generator.state = np_state
            for name, state in streams.items():
                config.torch_rng(name).set_state(state)
            torch.set_num_threads(threads)


def simulate(device="cpu", quick=False, seed=380214):
    """Run one fixed-budget sweep. Timings include setup and decoding, not plotting."""
    import sionna
    import torch

    if device not in ("cpu", "cuda"):
        raise ValueError("Expected cpu or cuda")
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested, but the installed PyTorch cannot use CUDA")
    if not 0 <= seed <= 2**32 - 1:
        raise ValueError("Seed must be in [0, 2**32 - 1]")
    grid = QUICK_DB if quick else SWEEP_DB
    blocks, batch_size = (16, 16) if quick else (256, 64)
    points, checks = [], []
    start = perf_counter()
    with _runtime(device, seed):
        for mcs in MCS:
            series = _profile(mcs, grid, blocks, batch_size, seed)
            points.extend(series)
            checks.append(check_curve(series))
    return {
        "device": device,
        "device_name": torch.cuda.get_device_name(0) if device == "cuda" else platform.machine(),
        "sionna": sionna.__version__,
        "torch": torch.__version__,
        "channel": "AWGN",
        "domain": "frequency",
        "prbs": 4,
        "layers": 1,
        "mcs_table": 1,
        "seed": seed,
        "batch_size": batch_size,
        "quick": quick,
        "elapsed_s": round(perf_counter() - start, 6),
        "points": points,
        "checks": checks,
        "passed": all(c["passed"] for c in checks),
    }


def plot(report, path):
    """Plot empirical zeros at zero and Wilson intervals on the block panel."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.ticker import PercentFormatter

    fig = Figure(figsize=(12, 5.7), facecolor="#f6f8fc")
    FigureCanvasAgg(fig)
    left, right = fig.subplots(1, 2)
    fig.subplots_adjust(left=0.075, right=0.97, top=0.70, bottom=0.20, wspace=0.23)
    ink, muted = "#12253c", "#486079"
    fig.text(0.043, 0.884, "5G NR uplink  /  AWGN", size=22, weight="bold", color=ink)
    total = sum(p["blocks"] for p in report["points"])
    fig.text(
        0.044,
        0.819,
        f"PUSCH    •    4 PRBs    •    1 layer    •    {total:,} blocks"
        f"    •    {report['device'].upper()}",
        size=11,
        color=muted,
    )
    for axis, title in [(left, "Bit error rate"), (right, "Block error rate")]:
        axis.set_title(title, loc="left", color=ink, size=14, pad=12, weight="bold")
        axis.grid(axis="y", color="#dce4ef", linewidth=0.8)
        axis.set_axisbelow(True)
        axis.set_xlabel(r"$E_b/N_0$  (dB)", color=muted, labelpad=7)
        axis.set_xticks(range(-4, 21, 4))
        axis.set_xlim(-5, 21)
        axis.tick_params(colors=muted, length=0, pad=6)
        axis.yaxis.set_major_formatter(PercentFormatter(xmax=1, decimals=0))
        for spine in axis.spines.values():
            spine.set_visible(False)
    for mcs, color, marker in zip(MCS, ("#007b72", "#3f59ba", "#bc5414"), ("o", "s", "^")):
        rows = [p for p in report["points"] if p["mcs"] == mcs]
        x = [p["ebno_db"] for p in rows]
        mod = {2: "QPSK", 4: "16-QAM", 6: "64-QAM"}[rows[0]["qm"]]
        for axis, metric in [(left, "ber"), (right, "bler")]:
            axis.plot(
                x,
                [p[metric] for p in rows],
                color=color,
                marker=marker,
                markeredgecolor="white",
                linewidth=2,
                markersize=7,
                label=f"MCS {mcs}   {mod}",
            )
        lo, hi = zip(*(p["bler_ci95"] for p in rows))
        right.fill_between(x, lo, hi, color=color, alpha=0.11, linewidth=0)
    right.set_ylim(-0.05, 1.05)
    fig.legend(
        *left.get_legend_handles_labels(),
        loc="upper right",
        bbox_to_anchor=(0.971, 0.974),
        ncol=3,
        frameon=False,
        fontsize=10,
        labelcolor=ink,
        columnspacing=1.3,
    )
    fig.text(
        0.043,
        0.04,
        "Shading shows pointwise 95% Wilson intervals for BLER."
        "    Zero means no errors observed in this sample.",
        color=muted,
        size=10,
    )
    fig.savefig(path, dpi=160)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("reports/link"))
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--seed", type=int, default=380214)
    parser.add_argument("--quick", action="store_true", help="Use 3 points × 16 blocks per MCS")
    parser.add_argument("--baseline", type=Path, help="Compare BLER with a prior results.json")
    args = parser.parse_args(argv)
    if args.baseline and args.baseline.resolve() == (args.output / "results.json").resolve():
        parser.error("Choose an output directory distinct from the baseline")
    baseline = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
    report = simulate(args.device, args.quick, args.seed)
    if args.baseline:
        comparison = compare_bler(report, baseline)
        report["comparison"] = comparison
        report["passed"] = report["passed"] and comparison["passed"]
        print("BLER comparison:", "PASS" if comparison["passed"] else comparison["failures"])
    args.output.mkdir(exist_ok=True, parents=True)
    (args.output / "results.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    plot(report, args.output / "curves.png")
    for check in report["checks"]:
        print(f"MCS {check['mcs']:2}: " + ("PASS" if check["passed"] else ", ".join(check["failures"])))
    print(f"{len(report['points'])} points on {report['device_name']} in {report['elapsed_s']:.2f}s")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
