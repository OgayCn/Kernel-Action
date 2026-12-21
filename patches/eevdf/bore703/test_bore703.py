"""Offline arithmetic and branch oracles for the fixed-on BORE 7.0.3 design.

All times are in ns except cap_us. No kernel source is executed or built.
Line references below use the pinned, unmodified 7.0.3 patch.
"""

import argparse
import hashlib
from pathlib import Path
import unittest


PATCH_SHA256 = "d8b82db8dd1b7bc6ed920c0ade3eb8fdc45c64b139c7f3cb0b3f6a82dbe23625"
U64_MAX = (1 << 64) - 1
MAX_Q8 = 40 * 256 - 1
MS = 1_000_000


def penalty(t, offset=24, scale=1536):
    """L330–336, 361–369. Linear interpolation within each power-of-two bin."""
    if not (0 <= t <= U64_MAX and 0 <= offset <= 63 and 0 <= scale <= 4095):
        raise ValueError("outside the reference domain")
    if not t:
        return 0
    exponent = t.bit_length()
    base = 1 << (exponent - 1)
    fraction = (t - base) * 256 // base
    excess = max(0, (exponent - offset) * 256 + fraction)
    return min(MAX_Q8, excess * scale // 1024)


def active_score(prev, curr, kthread=False):
    """L411–435. No smoothing on the running task."""
    return 0 if kthread else max(prev, curr) // 256


def restart(prev, curr, shift=1):
    """L378–384, 437–444. Return the next prev_penalty, in Q8."""
    if curr <= prev:
        return curr
    return prev + (curr - prev + (1 << shift) - 1) // (1 << shift)


def signed_delta(a, b):
    diff = (a - b) & U64_MAX
    return diff if diff < 1 << 63 else diff - (1 << 64)


def place(vruntime, full_slice, now, stamp, *, cap_us=16_000, wake=True,
          initial=False, delayed=False, task=True, futex=False, relative=None):
    """L343–359, 1168–1211. Return (deadline, remaining sleep timestamp).

    Inputs are post-placement vruntime and the already weight-scaled full
    virtual slice. relative is a saved relative deadline, including zero.
    """
    if relative is not None:
        return (vruntime + relative) & U64_MAX, stamp
    vslice = 0 if task and futex else full_slice >> int(initial or wake)
    deadline = (vruntime + vslice) & U64_MAX
    if cap_us and task and wake and not delayed and stamp:
        slept = signed_delta(now, stamp)
        if slept > 0:
            stamp = 0
            credit = min(slept, cap_us * 1000)
            if deadline > credit:
                deadline -= credit
    return deadline, stamp


def protect(level, wake_weight, *, curr_weight=1024, curr_ok=True, wake_ok=True,
            wake_deadline=99, curr_deadline=100, task=True, futex=False,
            parity=True, protected=True, short_cancel=False):
    """L703–721, 1061–1077, 1101–1129, 1303–1310.

    Return (weight cancellation condition, current-entity fast return).
    short_cancel supplies the separate do_preempt_short() outcome.
    """
    cond, prefer = level in (1, 2), level >= 2
    heavier = wake_weight > curr_weight if prefer else wake_weight >= curr_weight
    earlier = signed_delta(wake_deadline, curr_deadline) < 0
    cancel = parity and cond and heavier and wake_ok and (earlier or not curr_ok)
    fast = (parity and curr_ok and protected and (cond or prefer)
            and not (task and futex) and not cancel and not short_cancel)
    return cancel, fast


class Reference703(unittest.TestCase):
    def test_q8_vectors(self):
        # burst, curr penalty, score while active, prev after first restart.
        for ns, curr, score, after in (
            (0, 0, 0, 0), (1, 0, 0, 0), (1 << 23, 0, 0, 0),
            (8_421_375, 0, 0, 0), (8_421_376, 1, 0, 1),
            (13_991_935, 255, 0, 128), (13_991_936, 256, 1, 128),
            ((1 << 24) - 1, 382, 1, 191), (1 << 24, 384, 1, 192),
            (1 << 25, 768, 3, 384), (936_783_906_865_151, 10_237, 39, 5119),
            (936_783_906_865_152, 10_239, 39, 5120),
            (1 << 63, 10_239, 39, 5120), (U64_MAX, 10_239, 39, 5120),
        ):
            with self.subTest(ns=ns):
                q = penalty(ns)
                self.assertEqual((q, active_score(0, q), restart(0, q)),
                                 (curr, score, after))

    def test_q8_source_shifts(self):
        # Check each distinct mantissa against the original 64-bit CLZ shifts.
        for width in range(1, 65):
            for mant in range(1 << min(8, width - 1)):
                value = (1 << (width - 1)) + (mant << max(0, width - 9))
                clz = 64 - width
                fraction = ((value << (clz + 1)) & U64_MAX) >> 56
                greed = ((64 - clz) << 8) | fraction
                diff = max(0, greed - (24 << 8))
                self.assertEqual(penalty(value), min(10239, diff * 1536 >> 10))
        self.assertEqual(penalty(U64_MAX, 63, 0), 0)
        self.assertEqual(penalty(U64_MAX, 63, 4095), 2043)
        self.assertEqual(penalty(1, 0, 4095), 1023)

    def test_restart_only_smooths_rises(self):
        self.assertEqual([restart(100, 109, s) for s in range(4)], [109, 105, 103, 102])
        for shift in range(4):
            self.assertEqual(restart(768, 384, shift), 384)
            self.assertEqual(restart(768, 768, shift), 768)
            self.assertEqual(restart(768, 769, shift), 769)
        self.assertEqual(active_score(768, 384), 3)
        self.assertEqual(active_score(384, 768), 3)
        self.assertEqual(active_score(384, 768, kthread=True), 0)

    def test_credit_cap_and_strict_deadline(self):
        for slept in (1, 16 * MS - 1, 16 * MS, 16 * MS + 1, 20 * MS):
            result = place(28 * MS, 4 * MS, 10 + slept, 10)
            self.assertEqual(result, (30 * MS - min(slept, 16 * MS), 0))
        for deadline, expected in ((16 * MS - 1, 16 * MS - 1),
                                   (16 * MS, 16 * MS), (16 * MS + 1, 1)):
            result = place(deadline - 2 * MS, 4 * MS, 21 * MS, MS)
            self.assertEqual(result, (expected, 0))
            self.assertEqual(place(100, 8, 22 * MS, result[1]), (104, 0))

    def test_rq_clock_and_zero_sentinel(self):
        for now in (9, 10, 10 + (1 << 63)):
            self.assertEqual(place(100, 8, now, 10), (104, 10))
        self.assertEqual(place(100, 8, 7, 0), (104, 0))
        self.assertEqual(place(100, 8, 3, U64_MAX - 1), (99, 0))

    def test_placement_precedence(self):
        for kw in (dict(cap_us=0), dict(task=False), dict(delayed=True)):
            self.assertEqual(place(100, 9, 20, 10, **kw), (104, 10))
        self.assertEqual(place(100, 9, 20, 10, wake=False), (109, 10))
        self.assertEqual(place(100, 9, 20, 10, wake=False, initial=True), (104, 10))
        self.assertEqual(place(100, 9, 20, 10, initial=True), (94, 0))
        self.assertEqual(place(100, 9, 20, 10, futex=True), (90, 0))
        self.assertEqual(place(100, 9, 20, 10, futex=True, relative=0), (100, 10))
        self.assertEqual(place(100, 9, 20, 10, relative=-2), (98, 10))

    def test_protection_table(self):
        # '-' no fast return, 'W' weight condition true, 'P' protection kept.
        for level, row in enumerate(('---', 'PWW', 'PPW', 'PPP')):
            for weight, expected in zip((900, 1024, 1200), row):
                with self.subTest(level=level, weight=weight):
                    self.assertEqual(protect(level, weight), (expected == 'W', expected == 'P'))

    def test_weight_condition_is_not_a_pick_result(self):
        for kw in (dict(wake_ok=False), dict(wake_deadline=100), dict(wake_deadline=101)):
            self.assertEqual(protect(1, 1024, **kw), (False, True))
        self.assertEqual(protect(1, 1024, curr_ok=False, wake_deadline=101), (True, False))
        self.assertEqual(protect(1, 1024, parity=False), (False, False))
        self.assertEqual(protect(1, 1024, wake_deadline=U64_MAX), (True, False))
        self.assertEqual(protect(3, 1200, short_cancel=True), (False, False))
        self.assertEqual(protect(3, 1200, protected=False), (False, False))
        self.assertEqual(protect(3, 1200, futex=True), (False, False))
        self.assertEqual(protect(3, 1200, task=False), (False, True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--patch", type=Path, help="check the original patch SHA-256 first")
    args = parser.parse_args()
    if args.patch is not None:
        if hashlib.sha256(args.patch.read_bytes()).hexdigest() != PATCH_SHA256:
            parser.error("source digest differs from the pinned BORE 7.0.3 patch")
        print("BORE 7.0.3 source SHA-256 verified", flush=True)
    unittest.main(argv=[__file__], verbosity=2)
