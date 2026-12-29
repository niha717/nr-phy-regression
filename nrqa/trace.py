"""Probe the PUSCH-to-TBS call boundary and replay the rounding controls on CPU."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

from .audit import measure
from .cases import collect
from .oracle import mcs, tbs


def trace():
    import sionna
    from sionna.phy import config
    from sionna.phy.nr import pusch_config

    config.device = "cpu"
    calculate = pusch_config.calculate_tb_size
    suite, _ = collect()
    cases = {case["id"]: case for case in suite}
    profiles = []
    for name in ("P02", "A23", "A24"):
        case = cases[name]
        p = case["inputs"]
        qm, rate = mcs(p["mcs_index"])
        re = 168 - p["dmrs_re"]
        exact = min(156, re) * p["prbs"] * qm * rate / 1024
        with patch.object(pusch_config, "calculate_tb_size", wraps=calculate) as spy:
            actual = measure(case)
        # A wrapping Mock records arguments but not the wrapped return value.
        # Replay the exact call to recover num_cb, checking TBS against the property.
        args, kwargs = spy.call_args
        target = kwargs["target_tb_size"]
        replay = calculate(*args, **kwargs)
        if int(replay[0]) != actual:
            raise RuntimeError(f"{name}: replay did not reproduce PUSCHConfig.tb_size")
        profiles.append(
            {
                "id": name,
                **p,
                "re_before_cap": re,
                "reference_re_per_prb": min(156, re),
                "reference_n_info": exact,
                "target_tb_size": float(target),
                "target_type": type(target).__name__,
                "tbs": actual,
                "expected": case["expected"],
                "num_cb": int(replay[2]),
            }
        )

    controls = []
    for n in (4183, 4184, 4185, 4312, 4439, 4440, 4441, 8343, 8344, 8345, 4952, 4952.390625):
        # The final pair isolates the P02 input precision with its own MCS and budget.
        qm, rate, bits = (2, 602 / 1024, 8424) if n in (4952, 4952.390625) else (4, 0.5, 20000)
        result = calculate(
            modulation_order=qm,
            target_coderate=rate,
            target_tb_size=n,
            num_coded_bits=bits,
            return_cw_length=False,
        )
        controls.append(
            {
                "n_info": n,
                "modulation_order": qm,
                "rate_x1024": int(1024 * rate),
                "num_coded_bits": bits,
                "tbs": int(result[0]),
                "expected": tbs(n, rate),
                "num_cb": int(result[2]),
            }
        )
    return {"sionna": sionna.__version__, "device": "cpu", "pusch": profiles, "controls": controls}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("reports/trace.json"))
    path = parser.parse_args().output
    result = trace()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Sionna {result['sionna']}: CPU trace saved to {path}")


if __name__ == "__main__":
    main()
