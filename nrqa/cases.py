"""Validate untrusted proposals. Only the independent oracle can label cases."""

import json
from pathlib import Path

from .oracle import pusch_tbs, tbs

DATA = Path(__file__).resolve().parents[1] / "data"
FIELDS = {"unit": {"n_info", "rate_x1024"}, "pusch": {"prbs", "mcs_index", "dmrs_re"}}


def read(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, list) or len(value) > 256:
        raise ValueError("A JSON list of at most 256 candidates is required")
    return value


def validate(obj):
    if not isinstance(obj, dict) or not isinstance(obj.get("kind"), str):
        raise ValueError("Expected a case object with kind")
    k = obj["kind"]
    if k not in FIELDS or set(obj) != FIELDS[k] | {"kind", "reason"}:
        raise ValueError("Unexpected fields or kind. Model-supplied labels are forbidden")
    if not isinstance(obj["reason"], str) or not 1 <= len(obj["reason"].strip()) <= 200:
        raise ValueError("Expected a short rationale")
    p = {x: obj[x] for x in sorted(FIELDS[k])}
    if k == "unit":
        n, r = p["n_info"], p["rate_x1024"]
        if type(n) not in (int, float) or not 24 <= n <= 18000 or (n * 4) % 1:
            raise ValueError("N_info must be a multiple of 0.25 in 24..18000")
        if type(r) is not int or not 100 <= r <= 948:
            raise ValueError("Invalid scaled rate")
        expected = tbs(n, r / 1024)
    else:
        if (
            any(type(v) is not int for v in p.values())
            or not 1 <= p["prbs"] <= 100
            or p["dmrs_re"] not in (6, 12, 24)
        ):
            raise ValueError("Outside supported allocation profile")
        expected = pusch_tbs(**p)
    return k, p, expected


def collect(proposals=DATA / "proposals.json"):
    suite, rejected, seen = [], [], set()
    base, extra = read(DATA / "baseline.json"), read(proposals)
    counters = {"U": 0, "P": 0, "A": 0}
    for i, obj in enumerate(base + extra):
        manual = i < len(base)
        try:
            k, p, expected = validate(obj)
            key = k, tuple(p.items())
            if key in seen:
                raise ValueError("Duplicate input")
        except ValueError as exc:
            if manual:
                raise
            rejected.append({"position": i - len(base) + 1, "error": str(exc)})
            continue
        seen.add(key)
        prefix = k[0].upper() if manual else "A"
        counters[prefix] += 1
        suite.append(
            {
                "id": f"{prefix}{counters[prefix]:02}",
                "kind": k,
                "inputs": p,
                "expected": expected,
                "reason": obj["reason"].strip(),
            }
        )
    return suite, rejected


# Frozen risk checklist for the comparison, not a claim about all 3GPP features.
# Pair checks require matching controls: changing several variables does not count.
def checklist(suite):
    unit = {(c["inputs"]["n_info"], c["inputs"]["rate_x1024"]) for c in suite if c["kind"] == "unit"}
    uplink = {
        (p["prbs"], p["mcs_index"], p["dmrs_re"])
        for c in suite
        if c["kind"] == "pusch"
        for p in [c["inputs"]]
    }

    def sequence(*values):
        return all((n, 512) in unit for n in values)

    def mcs_pair(i):
        return any(j == i and (b, j + 1, d) in uplink for b, j, d in uplink)

    def dmrs_pair(d):
        return any(e == d and (b, j, 12) in uplink for b, j, e in uplink)

    return {
        "3824 分支两侧及等号": sequence(3823, 3824, 3825),
        "偶数舍入中点及相邻值": sequence(4183, 4184, 4185),
        "奇数舍入中点": sequence(4312),
        "固定 MCS 的相邻 PRB": all((b, 8, 12) in uplink for b in (26, 27, 28)),
        "最小传输块": sequence(24),
        "小块查表间隙": sequence(199, 200),
        "带小数的分支越界": any(3824 < n < 3825 for n, _ in unit),
        "四分之一码率临界值": any(
            n > 3824 and all((n, r) in unit for r in (255, 256, 257)) for n, _ in unit
        ),
        "量化后跨越 8424": sequence(8343, 8344, 8345),
        "MCS 表两端": {0, 28} <= {i for _, i, _ in uplink},
        "QPSK 到 16-QAM": mcs_pair(9),
        "16-QAM 到 64-QAM": mcs_pair(16),
        "156 RE 上限": dmrs_pair(6),
        "DM-RS 开销翻倍": dmrs_pair(24),
    }


def coverage(suite):
    base = checklist([c for c in suite if not c["id"].startswith("A")])
    full = checklist(suite)
    return {
        "base": [k for k, hit in base.items() if hit],
        "all": [k for k, hit in full.items() if hit],
        "total": list(full),
    }
