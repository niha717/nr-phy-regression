"""Independent transport-block size oracle for a single-layer NR PUSCH.

Reference: 3GPP TS 38.214 V18.2.0, §§6.1.4.1–2 and 5.1.3.2.
https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/18.02.00_60/ts_138214v180200p.pdf

The model covers new transmissions on MCS table 1, without transform
precoding. Only the Python standard library is used to obtain expected values.
"""

from bisect import bisect_left
from decimal import Decimal
from fractions import Fraction

Number = int | float | Decimal | Fraction

# Table 5.1.3.1-1, selected for this PUSCH profile by §6.1.4.1.
# Each entry is a target code rate in units of 1/1024.
_RATES = (
    120,
    157,
    193,
    251,
    308,
    379,
    449,
    526,
    602,
    679,  # QPSK
    340,
    378,
    434,
    490,
    553,
    616,
    658,  # 16-QAM
    438,
    466,
    517,
    567,
    616,
    666,
    719,
    772,
    822,
    873,
    910,
    948,  # 64-QAM
)

# Table 5.1.3.2-1, in ascending index order. These are the allowable small
# transport block sizes (bits), not a list of raw input thresholds.
_SMALL_TBS = (
    24,
    32,
    40,
    48,
    56,
    64,
    72,
    80,
    88,
    96,
    104,
    112,
    120,
    128,
    136,
    144,
    152,
    160,
    168,
    176,
    184,
    192,
    208,
    224,
    240,
    256,
    272,
    288,
    304,
    320,
    336,
    352,
    368,
    384,
    408,
    432,
    456,
    480,
    504,
    528,
    552,
    576,
    608,
    640,
    672,
    704,
    736,
    768,
    808,
    848,
    888,
    928,
    984,
    1032,
    1064,
    1128,
    1160,
    1192,
    1224,
    1256,
    1288,
    1320,
    1352,
    1416,
    1480,
    1544,
    1608,
    1672,
    1736,
    1800,
    1864,
    1928,
    2024,
    2088,
    2152,
    2216,
    2280,
    2408,
    2472,
    2536,
    2600,
    2664,
    2728,
    2792,
    2856,
    2976,
    3104,
    3240,
    3368,
    3496,
    3624,
    3752,
    3824,
)


def _positive(value: Number, field: str) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, Fraction)):
        raise ValueError(f"{field} must be numeric")
    try:
        exact = Fraction(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"{field} must be finite") from exc
    if exact <= 0:
        raise ValueError(f"{field} must be positive")
    return exact


def mcs(index: int) -> tuple[int, int]:
    """Return (Qm, 1024 * R), excluding reserved table-1 indices 29–31."""
    if type(index) is not int or not 0 <= index < len(_RATES):
        raise ValueError("MCS table 1 requires an integer index in 0..28")
    qm = 2 if index < 10 else 4 if index < 17 else 6
    return qm, _RATES[index]


def tbs(n_info: Number, rate: Number = 0.5) -> int:
    """Apply §5.1.3.2 steps 2–4 to the unquantized N_info and normalized rate."""
    info = _positive(n_info, "n_info")
    r = _positive(rate, "rate")
    if r > 1:
        raise ValueError("rate must be at most 1")

    # For x >= 1, floor(log2(x)) = floor(x).bit_length() - 1.
    # The small branch clamps n to 3, including inputs less than one.
    if info <= 3824:
        step = 1 << max(3, int(info).bit_length() - 7)
        quantized = max(24, (info // step) * step)
        return _SMALL_TBS[bisect_left(_SMALL_TBS, quantized)]

    offset = info - 24
    step = 1 << (int(offset).bit_length() - 6)
    # Exact half steps round upward. Python round() would use ties-to-even.
    quantized = max(3840, ((offset + step // 2) // step) * step)
    with_crc = quantized + 24
    if r <= Fraction(1, 4):
        blocks = (with_crc + 3815) // 3816
    elif quantized > 8424:
        blocks = (with_crc + 8423) // 8424
    else:
        blocks = 1
    multiple = 8 * blocks
    return multiple * ((with_crc + multiple - 1) // multiple) - 24


def pusch_tbs(prbs: int, mcs_index: int, dmrs_re: int = 12) -> int:
    """Return TBS in bits for one 14-symbol slot, one layer and zero xOverhead.

    dmrs_re counts REs unavailable to data per PRB over the whole allocation.
    The four supported DM-RS budgets and 1–275 PRBs define this test profile.
    """
    if type(prbs) is not int or not 1 <= prbs <= 275:
        raise ValueError("prbs must be an integer in 1..275")
    if type(dmrs_re) is not int or dmrs_re not in (6, 12, 18, 24):
        raise ValueError("dmrs_re must be one of 6, 12, 18, 24")
    qm, scaled_rate = mcs(mcs_index)
    rate = Fraction(scaled_rate, 1024)
    # §6.1.4.2 caps the data RE count before multiplying by the PRB count.
    n_re = min(156, 12 * 14 - dmrs_re) * prbs
    return tbs(n_re * qm * rate, rate)
