"""Hand-checked reference vectors. These tests run without the simulator."""

from decimal import Decimal
from fractions import Fraction
from itertools import product
from unittest import TestCase

from nrqa.oracle import mcs, pusch_tbs, tbs


class TestTransportBlockSize(TestCase):
    def test_planned_function_vectors(self):
        for n_info, expected in (
            (3823, 3824),
            (3824, 3824),
            (3825, 3840),
            (4183, 4096),
            (4184, 4224),  # 32.5 steps -> 33, unlike ties-to-even
            (4185, 4224),
            (4312, 4352),  # 33.5 steps -> 34 under both rules
        ):
            with self.subTest(n_info=n_info):
                self.assertEqual(tbs(n_info), expected)

    def test_small_table_lower_bound_and_gaps(self):
        # 100 rounds down to 96. 207 rounds down to 200, then up to
        # the first table entry >= 200. The next value after 3752 is 3824.
        for n_info, expected in (
            (Fraction(1, 2), 24),
            (24, 24),
            (100, 96),
            (207, 208),
            (3752, 3752),
            (3776, 3824),
        ):
            with self.subTest(n_info=n_info):
                self.assertEqual(tbs(n_info), expected)

    def test_no_fractional_information_loss(self):
        # A binary64 conversion would erase both of these displacements.
        epsilon = Fraction(1, 10**24)
        self.assertEqual(tbs(3824 + epsilon), 3840)
        self.assertEqual(tbs(4184 - epsilon), 4096)

    def test_low_rate_cutoff(self):
        # At R=1/4, 4224 + 24 bits need two blocks with 16-bit alignment.
        self.assertEqual(tbs(4184, Fraction(1, 4)), 4232)
        self.assertEqual(tbs(4184, Decimal("0.25000000000000000001")), 4224)

    def test_segmentation_uses_quantized_value(self):
        # 8344 is the half step between 8192 and 8448 after subtracting 24.
        # 8448 exceeds 8424 even though both raw inputs are below 8424.
        self.assertEqual(tbs(8343, 0.5), 8192)
        self.assertEqual(tbs(8344, 0.5), 8456)  # two blocks
        self.assertEqual(tbs(8344, 0.2), 8448)  # three blocks

    def test_invalid_numbers(self):
        for value in (0, -1, True, None, "1", float("inf"), float("nan")):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "n_info"):
                    tbs(value)
                with self.assertRaisesRegex(ValueError, "rate"):
                    tbs(100, value)
        with self.assertRaisesRegex(ValueError, "rate"):
            tbs(100, 1024)


class TestSingleLayerPusch(TestCase):
    def test_table_one_modulation_transitions(self):
        for index, expected in (
            (0, (2, 120)),
            (8, (2, 602)),
            (9, (2, 679)),
            (10, (4, 340)),
            (16, (4, 658)),
            (17, (6, 438)),
            (28, (6, 948)),
        ):
            with self.subTest(index=index):
                self.assertEqual(mcs(index), expected)

    def test_planned_pusch_vectors(self):
        for prbs, expected in ((26, 4736), (27, 4992), (28, 5120)):
            with self.subTest(prbs=prbs):
                self.assertEqual(pusch_tbs(prbs, 8), expected)

    def test_per_prb_cap_and_dmrs_overhead(self):
        # The first two configurations both yield 156 REs per PRB.
        self.assertEqual(pusch_tbs(27, 8, 6), 4992)
        self.assertEqual(pusch_tbs(27, 8, 12), 4992)
        self.assertEqual(pusch_tbs(27, 8, 18), 4736)
        self.assertEqual(pusch_tbs(27, 8, 24), 4608)

    def test_prb_extremes(self):
        self.assertEqual(pusch_tbs(1, 0), 32)
        self.assertEqual(pusch_tbs(275, 28), 237776)

    def test_all_allocations_are_byte_aligned_and_nondecreasing(self):
        # Invariants of the reference model across the supported grid.
        # This sweep is not a comparison against simulator outputs.
        for index, dmrs in product(range(29), (6, 12, 18, 24)):
            with self.subTest(index=index, dmrs=dmrs):
                sizes = [pusch_tbs(prbs, index, dmrs) for prbs in range(1, 276)]
                self.assertEqual(sizes, sorted(sizes))
                self.assertTrue(all(size > 0 and size % 8 == 0 for size in sizes))

    def test_invalid_configuration(self):
        for index in (-1, 29, 30, 31, 32, True, 8.0):
            with self.assertRaisesRegex(ValueError, "MCS"):
                mcs(index)
        for prbs in (0, 276, False, 3.5):
            with self.assertRaisesRegex(ValueError, "prbs"):
                pusch_tbs(prbs, 0)
        for dmrs in (0, 5, 30, 6.0, True):
            with self.assertRaisesRegex(ValueError, "dmrs_re"):
                pusch_tbs(1, 0, dmrs)
