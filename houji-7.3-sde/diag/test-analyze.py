#!/usr/bin/env python3
"""Synthetic DISPLAY-DIAG regression tests. Run with python3 -B test-analyze.py."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from analyze import analyze, cadence, signals

PROTECTION = "write protection: read-only disks 6, rejected commands 0\n"
BEGIN = """HOUJI-SDE: display test START
HOUJI-SDE: upstream display driver released the hardware
HOUJI-SDE: insmod returned 0
KMS-TEST: /dev/dri/card1 is msm_drm
"""
TRACE = """HOUJI-DSI: first packet type=0x39 flags=0x2 ctrl_flags=0x4
HOUJI-DSI: first-kick irq=42 isr=0 done=0 mask=0x1 int=2 ctrl=3 status=0 fifo=4
HOUJI-DSI: trig=0x4 dma=0x20 len=8 addr_matches=1 lane=0 phy_err=0 timeout=0 clk=0x1
HOUJI-DSI: parent routed DSI0 to irq=42
HOUJI-DSI: first ISR status=1 errors=0
HOUJI-DSI: pll0 lock=1 status=1 cfg0=0xa cfg1=11
HOUJI-DSI: CCF Hz pll_byte=0 pll_dsi=0 byte=100000000 intf=0 pixel=160000000 esc=19200000
"""
END = """KMS-TEST: 240 flips in 2.10 s, vblank counter moved by 252
KMS-TEST: PASSED: check by eye
HOUJI-SDE: KMS events PASSED, panel requires visual confirmation
"""
REPORT = PROTECTION + "=== dmesg\n" + BEGIN + TRACE + END
DONE = """state: done
 screen: a display device exists
 last result: KMS events PASSED, panel requires visual confirmation
"""
UNCERTAIN = "kms_events_with_unresolved_checks"
TIMING = """KMS-TEST: marker row update us mean=29.1 max=79.8 final_y=2570 height=24
KMS-TEST: DRM sequence first=4294967280 last=228 delta 0=0 1=236 2=2 3=0 4+=1 back=0 outside=0 extra_vblanks=5
KMS-TEST: DRM intervals us n=239 mean=8511.2 min=8221 p50=8333 p95=8391 max=33327 bad_time=0
"""
EVENT = ("KMS-TEST: event counters start=4294967279 end=235 first_change_flip=2 last_change_flip=240 "
         "same_seq_time=0 receipt_us n=239 min=7600 p50=8300 p95=8625 max=33000\n")
SECOND = EVENT.replace("4294967279 end=235", "299 end=552").replace("8625", "8750")
SAMPLE = "HOUJI-FLIP: crtc=50 n=60 cached=43 refreshed=44\n"


def measured(rows):
    return (rows.replace("KMS-TEST: DRM sequence first=429", EVENT + "KMS-TEST: DRM sequence first=429")
            .replace("KMS-TEST: DRM sequence first=300", SECOND + "KMS-TEST: DRM sequence first=300"))


ROUND = BEGIN + END.replace("KMS-TEST: PASSED:", measured(TIMING) + "KMS-TEST: PASSED:")


COMBINED = "KMS events PASSED before and after KGSL open, check both phases by eye"
BOTH_DONE = "state: done\n screen: a display device exists\n last result: " + COMBINED + "\n"
BOOT = "KGSL-STEP: gen7_hwsched_first_boot:847 gen7_hwsched_gpu_boot"
OFF = "KGSL-STEP: GPU power off returned 0"
LEGACY_HANDOFF = """HOUJI-SDE: upstream display driver released the hardware
HOUJI-SDE: insmod returned 0
"""
EARLY_HANDOFF = """HOUJI-SDE: coexist handoff v1 /soc
HOUJI-SDE-EARLY: start board
HOUJI-SDE-EARLY: start upstream
HOUJI-SDE-EARLY: upstream card2-DSI-1
HOUJI-SDE-EARLY: start console
HOUJI-SDE-EARLY: start unbind
HOUJI-SDE-EARLY: start release
HOUJI-SDE-EARLY: start insmod
HOUJI-SDE-EARLY: start vendor
HOUJI-SDE-EARLY: READY msm_drm card0-DSI-1 connected 1200x2670
HOUJI-SDE: coexist handoff returned 0
"""
BOTH = """HOUJI-SDE: display test START 7.3.6-test
HOUJI-SDE: upstream display driver released the hardware
HOUJI-SDE: insmod returned 0
HOUJI-SDE: coexist KMS start
KMS-TEST: /dev/dri/card0 is msm_drm
KMS-TEST: XR24 pitch=4800,4800 bars: white yellow cyan green magenta red blue dark-grey
KMS-TEST: SETCRTC returned, panel output still needs visual confirmation
KMS-TEST: COEXIST FORWARD
KMS-TEST: 240 flips in 2.10 s, vblank counter moved by 252
""" + TIMING + """KMS-TEST: COEXIST READY
HOUJI-SDE: coexist forward complete
HOUJI-SDE: coexist loading msm_kgsl.ko
HOUJI-SDE: coexist insmod returned 0
HOUJI-SDE: coexist KGSL open START
KGSL-TEST: opening the device starts the GPU
KGSL-TEST: 1 open device: ok
KGSL-TEST: 2 read properties: ok
KGSL-TEST: chip 0x43051401, gpu id 1, gmem 3072 KB, mmu 1
KGSL-TEST: close device: ok
HOUJI-SDE: coexist open returned 0
HOUJI-SDE: coexist power starts total failed 1 1 0
KMS-TEST: COEXIST REVERSE
KMS-TEST: 240 flips in 2.12 s, vblank counter moved by 253
""" + (TIMING.replace("2570", "60").replace("4294967280 last=228", "300 last=544")
       .replace("p95=8391", "p95=8412")) + """KMS-TEST: COEXIST PASSED
HOUJI-SDE: coexist reverse complete
HOUJI-SDE: """ + COMBINED + "\n"


def combined(rows=BOTH, off=OFF, boot=BOOT):
    detail = rows.replace("KGSL-TEST: 1 open", boot + "\nKGSL-TEST: 1 open")
    detail = detail.replace("KGSL-TEST: close", off + "\nKGSL-TEST: close")
    kernel = "".join(f"[   65.123][  T77] {line}\n" for line in detail.splitlines())
    return PROTECTION + rows.replace("HOUJI-SDE:", "== 65.12") + "=== dmesg\n" + TRACE + kernel


class TestDisplay(unittest.TestCase):
    def test_command_read_pointer(self):
        start = "HOUJI-SDE: starting kmstest RD_PTR v1\n"
        def samples(offset=0):
            return "".join(f"HOUJI-RD: enc=23 n={n} base={(offset+n-1) % 2**32} "
                           f"wr={(offset+n-1) % 2**32} end={(offset+n) % 2**32} us=7 "
                           f"waits={n} max_us=3566 timeouts=0\n" for n in (1, 2, 3, 4, 60, 120, 180, 240))

        rows = samples()
        template = PROTECTION + "=== dmesg\nHOUJI-RD: timeout older\n" + ROUND.replace(
            "KMS-TEST: 240 flips", start + "INSERT" + "KMS-TEST: 240 flips")
        result = signals(template.replace("INSERT", rows))
        self.assertEqual(result["stage"], "kms_events_only", result)
        self.assertEqual(result["read_pointer"]["waits"], 240)
        for bad in ("", rows + rows, rows + "HOUJI-RD: timeout\n", rows + start,
                    rows.replace("timeouts=0", "timeouts=1", 1),
                    rows.replace("n=240 ", "n=241 "), rows.replace("enc=23", "enc=24", 1),
                    rows.replace("end=1 ", "end=0 "), rows.replace("waits=2 ", "waits=3 "),
                    rows.replace("max_us=3566", "max_us=5"),
                    rows.replace("wr=0 ", "wr=1 "), rows.replace("waits=240", "waits=3")):
            self.assertNotEqual(signals(template.replace("INSERT", bad))["stage"], "kms_events_only")
        good = rows.replace("base=0 wr=0", "base=4294967295 wr=4294967295")
        self.assertEqual(signals(template.replace("INSERT", good))["stage"], "kms_events_only")
        # The counter can wrap between samples, including an unsampled interval.
        self.assertEqual(signals(template.replace("INSERT", samples(-30)))["stage"], "kms_events_only")

    @staticmethod
    def prime_rows():
        prefix = """KMS-TEST: DMABUF CPU writes to qcom,system, linear XR24 1200x2670 pitch=4800 bytes=12816384
KMS-TEST: 5 DMABUF allocate
KMS-TEST: 6 DMABUF import PRIME
KMS-TEST: 7 DMABUF add linear framebuffer
KMS-TEST: 8 DMABUF allocate
KMS-TEST: 9 DMABUF import PRIME
KMS-TEST: 10 DMABUF add linear framebuffer
KMS-TEST: PRIME two qcom,system framebuffers ready
"""
        end = "KMS-TEST: DMABUF CPU writes and DRM events only. No GPU rendering. Check the panel by eye.\n"
        rows = (BOTH.replace("coexist KMS start", "coexist KMS start PRIME")
                .replace("KMS-TEST: XR24", prefix + "KMS-TEST: XR24")
                .replace("KMS-TEST: COEXIST PASSED", end + "KMS-TEST: COEXIST PASSED"))
        rd = ["HOUJI-RD: enc=23 n=%d base=%d wr=%d end=%d us=0 waits=0 max_us=0 timeouts=0\n"
              % (i, i - 1, i, i) for i in (1, 2, 3, 4, *range(60, 481, 60))]
        measured_rd = measured(rows).replace("HOUJI-SDE: coexist KMS start",
                                             "HOUJI-SDE: starting kmstest RD_PTR v1\nHOUJI-SDE: coexist KMS start")
        measured_rd = measured_rd.replace("COEXIST FORWARD\n", "COEXIST FORWARD\n" + "".join(rd[:8]))
        measured_rd = measured_rd.replace("COEXIST REVERSE\n", "COEXIST REVERSE\n" + "".join(rd[8:]))
        return prefix, end, rows, rd, measured_rd

    def test_combined_prime(self):
        prefix, end, rows, rd, measured_rd = self.prime_rows()
        self.assertNotEqual(signals(combined(rows))["stage"], "coexist_events_only")
        report = measured(rows)
        result = analyze(self.export(combined(report), BOTH_DONE))
        self.assertEqual(result["stage"], "coexist_events_only")
        self.assertNotIn("read_pointer", result)  # B29 predates RD_PTR diagnostics.
        self.assertEqual(result["coexist"]["prime"],
                         dict(sequence_verified=True, gpu_rendering="unverified"))
        good = signals(combined(measured_rd))
        self.assertEqual(good["stage"], "coexist_events_only", good)
        self.assertNotIn("atomic", good["coexist"])
        self.assertEqual(good["read_pointer"]["events"], 480)
        no_start = measured_rd.replace("HOUJI-SDE: starting kmstest RD_PTR v1\n", "")
        for broken in (no_start, no_start.replace(rd[7], "")):
            bad = signals(combined(broken))
            self.assertEqual(bad["stage"], "coexist_with_unresolved_checks")
            self.assertIn("missing_read_pointer_samples", bad["trace_checks"])
        timeout = signals(combined(no_start.replace("timeouts=0", "timeouts=1", 1)))
        self.assertEqual(timeout["errors"]["read_pointer_timeout"], 1)
        for before, after in (("base=479 wr=480 end=480", "base=0 wr=1 end=1"),
                              ("base=299 wr=300 end=300", "base=239 wr=300 end=300"),
                              ("base=299 wr=300 end=300", "base=240 wr=241 end=241")):
            bad = signals(combined(measured_rd.replace(before, after)))
            self.assertEqual(bad["stage"], "coexist_with_unresolved_checks")
            self.assertIn("inconsistent_read_pointer_samples", bad["trace_checks"])
        for bad in (measured_rd.replace(rd[-1], ""), measured_rd.replace(rd[7], ""),
                    measured_rd.replace(rd[8], "").replace(rd[7], rd[7] + rd[8]),
                    measured_rd.replace(rd[7], rd[7] + "HOUJI-RD: timeout\n")):
            self.assertNotEqual(signals(combined(bad))["stage"], "coexist_events_only")
        for item in prefix.splitlines(keepends=True) + [end, "HOUJI-SDE: coexist KMS start PRIME\n", "4800,4800"]:
            for replacement in ("", item * 2):
                bad = report.replace(item, replacement, 1)
                self.assertNotEqual(signals(combined(bad))["stage"], "coexist_events_only", item)

    def atomic_rows(self):
        _, end, _, _, legacy = self.prime_rows()
        start = "coexist KMS start PRIME ATOMIC"
        old = "KMS-TEST: SETCRTC returned, panel output still needs visual confirmation\n"
        test = "KMS-TEST: ATOMIC TEST_ONLY ok primary XR24 full frame\n"
        mode = "KMS-TEST: ATOMIC modeset complete, nonblocking flips with OUT_FENCE_PTR\n"
        first = "KMS-TEST: ATOMIC verified commits=240 sync_files=240 matching_events=240\n"
        last = "KMS-TEST: ATOMIC verified commits=480 sync_files=480 matching_events=480\n"
        rows = (legacy.replace("coexist KMS start PRIME", start)
                .replace(old, test + mode)
                .replace("KMS-TEST: COEXIST READY", first + "KMS-TEST: COEXIST READY")
                .replace(end, last + end))
        return rows, (start, test, mode, first, last), (legacy, end, old)

    def test_combined_atomic_prime(self):
        rows, (start, test, mode, first, last), (legacy, end, old) = self.atomic_rows()
        log = combined(rows)
        result = analyze(self.export(log, BOTH_DONE))
        self.assertEqual(result["stage"], "coexist_events_only", result)
        self.assertNotIn("handoff", result["coexist"])
        self.assertTrue(result["coexist"]["atomic"]["sequence_verified"])
        self.assertEqual(result["read_pointer"]["events"], 480)
        for line in (start, test, mode, first, last):
            for broken in (log.replace(line, ""), log.replace(line, "", 1), log.replace(line, line * 2)):
                self.assertNotEqual(signals(broken)["stage"], "coexist_events_only", line)
        for broken in (rows.replace(start, "coexist KMS start PRIME"), rows.replace(test, old + test),
                       rows.replace(test + mode, mode + test),
                       rows.replace(first, "TEMP").replace(last, first).replace("TEMP", last),
                       rows.replace(last + end, end + last),
                       rows.replace("sync_files=240", "sync_files=239"),
                       rows.replace("matching_events=480", "matching_events=4800"),
                       legacy.replace("coexist KMS start PRIME", start)):
            s = signals(combined(broken))
            self.assertFalse(s["coexist"]["atomic"]["sequence_verified"])
            self.assertNotEqual(s["stage"], "coexist_events_only")
        no_rd = "".join(line for line in rows.splitlines(keepends=True)
                        if "HOUJI-RD:" not in line and "RD_PTR" not in line)
        self.assertIn("missing_read_pointer_samples", signals(combined(no_rd))["trace_checks"])
        self.assertEqual(signals(log + "KMS-TEST: ATOMIC fence TIMEOUT\n")["stage"], "output_error")

    def test_private_pass(self):
        original, (start, _, _, _, last), _ = self.atomic_rows()
        rows = original.replace(LEGACY_HANDOFF, EARLY_HANDOFF)
        lines = ("KMS-TEST: PRIVATE READY\nHOUJI-SDE: private baseline ready\n"
                 "KMS-TEST: PRIVATE BEGIN release retire\n"
                 "KMS-TEST: PRIVATE verified commits=240 pairs=240 elapsed_us=1995000\n")
        rows = rows.replace(start + "\n", start + "\nHOUJI-SDE: private trial v1\n")
        rows = rows.replace(last, last + lines)
        ending = "KMS-TEST: COEXIST PASSED\n"
        rows = rows.replace(ending, ending + "HOUJI-SDE: private endpoints recorded\n")

        def pair(first=1024, delta=240):
            return "".join(
                f"HOUJI-CMD: sample={i} card=0 v=1 enc=23 connector=52 crtc=37 wr_idx=51 done_idx=30 "
                f"route_change=0 skip=0 reset=0 empty=0 fb={n} changed={n} start={n} auto=0 wr_cb={n} "
                f"done_cb={n} idle=0 wr_expired=0 done_expired=0 replay=0 wr_pending=0 done_pending=0 "
                f"underrun=0 wr_irq={n} done_irq={n} release_id=37 release_commit={n} release_done={n} "
                f"release_error=0 release_reset=0 retire_id=52 retire_commit={n} retire_done={n} "
                f"retire_error=0 retire_reset=0 elapsed_ms={elapsed}\n"
                for i, n, elapsed in ((1, first, 0), (2, (first + delta) % 2**32, 2100)))

        def make(samples):
            return combined(rows).replace(ending, ending + samples, 1)

        good = make(pair())
        for log in (good, make(pair(2**32-27))):
            result = analyze(self.export(log, BOTH_DONE))
            self.assertEqual(result["stage"], "coexist_events_only", result)
            self.assertEqual(result["coexist"]["private_fences"]["status"], "matching_private_pairs_with_irqs")
        for old in ("private trial v1", "PRIVATE READY", "private baseline ready", "PRIVATE BEGIN release retire",
                    "PRIVATE verified", "commits=240 pairs=240", "private endpoints recorded"):
            for bad in (good.replace(old, "missing", 1), good.replace(old, "missing")):
                self.assertIn("private_fences_unverified", signals(bad)["trace_checks"])
        for bad in (make(""), make(pair() * 2), make(pair(delta=239)), make(pair(delta=0)),
                    make(pair().replace("card=0", "card=1")), make(pair().replace("enc=23", "enc=21")),
                    make(pair().replace("changed=1264", "changed=1263")),
                    make(pair().replace("retire_reset=0", "retire_reset=1", 1)),
                    good.replace("1995000", "2995000"), good.replace("1995000", "1500000"),
                    good.replace("1995000", "2000000", 1), good + pair()):
            result = signals(bad)
            self.assertIn("private_fences_unverified", result["trace_checks"], result)
            self.assertNotEqual(result["stage"], "coexist_events_only")

    def test_combined_early_handoff(self):
        original, _, _ = self.atomic_rows()
        rows = original.replace(LEGACY_HANDOFF, EARLY_HANDOFF)
        log = combined(rows)
        result = analyze(self.export(log, BOTH_DONE))
        self.assertEqual(result["stage"], "coexist_events_only", result)
        self.assertEqual(result["coexist"]["handoff"], dict(sequence_verified=True, card="card0",
                         last_phase="vendor", returned=0, timeout=False))
        self.assertTrue(result["coexist"]["atomic"]["sequence_verified"])
        self.assertEqual(result["read_pointer"]["events"], 480)
        self.assertEqual(signals(log.replace("upstream card2", "upstream card0"))["stage"],
                         "coexist_events_only")
        for line in EARLY_HANDOFF.splitlines(keepends=True):
            for broken in (rows.replace(line, ""), rows.replace(line, line * 2)):
                self.assertNotEqual(signals(combined(broken))["stage"], "coexist_events_only", line)
            pre = combined(rows.replace(line, "")).partition("=== dmesg")[0]
            self.assertNotEqual(signals(pre + "=== dmesg" + log.partition("=== dmesg")[2])["stage"],
                                "coexist_events_only", line)
        for bad in (rows.replace("connected 1200x2670", "connected 1200x26700"),
                    rows.replace("card0-DSI-1", "card0-DSI-2"),
                    rows.replace("start release", "start unbind"), rows.replace("/soc", "/soc@0"),
                    rows.replace("handoff returned 0", "handoff returned 124"),
                    rows.replace(EARLY_HANDOFF, EARLY_HANDOFF + LEGACY_HANDOFF),
                    rows.replace(EARLY_HANDOFF, ""),
                    rows.replace(EARLY_HANDOFF, "").replace("COEXIST FORWARD\n", "COEXIST FORWARD\n" + EARLY_HANDOFF),
                    self.prime_rows()[-1].replace(LEGACY_HANDOFF, EARLY_HANDOFF)):
            self.assertNotEqual(signals(combined(bad))["stage"], "coexist_events_only")
        mismatch = signals(log.replace("/dev/dri/card0", "/dev/dri/card2"))
        self.assertIn("early_card_mismatch", mismatch["trace_checks"])
        self.assertFalse(mismatch["coexist"]["atomic"]["sequence_verified"])

    def test_early_handoff_stopped(self):
        rows = "HOUJI-SDE: display test START 7.3.6-test\n" + EARLY_HANDOFF.partition(
            "HOUJI-SDE-EARLY: start release")[0]
        done = "state: done\n limited report: no live display query\n last result: display test FAILED\n"
        for failure, rc, stage in (("TIMEOUT unbind", 124, "handoff_timeout"),
                                   ("FAILED unbind rc=1", 1, "handoff_incomplete"),
                                   ("FAILED private_marker", 1, "handoff_incomplete")):
            report = combined(rows + f"HOUJI-SDE-EARLY: {failure}\nHOUJI-SDE: coexist handoff returned {rc}\n"
                              "HOUJI-SDE: display test FAILED\n")
            result = analyze(self.export(report, done, {"pstore/console.txt": combined()}))
            self.assertEqual((result["stage"], result["state_valid"]), (stage, True))
            info = result["coexist"]
            self.assertEqual(info["handoff"]["last_phase"], "unbind")
            self.assertFalse(info["handoff"]["sequence_verified"])
            self.assertNotIn("private_marker", json.dumps(result))
            self.assertNotIn("kgsl", info)
            self.assertNotIn("atomic", info)
        timeout = combined(rows + "HOUJI-SDE: coexist handoff returned 124\nHOUJI-SDE: coexist handoff HANGS\n")
        self.assertEqual(signals(timeout)["stage"], "handoff_timeout")
        # Old and new boots must not contribute evidence to each other.
        old = combined(self.atomic_rows()[0])
        result = analyze(self.export(old, BOTH_DONE, {"pstore/console.txt": timeout}))
        self.assertEqual(result["stage"], "coexist_events_only")
        self.assertEqual(result["previous_stages"], ["handoff_timeout"])
        self.assertNotIn("handoff", result["coexist"])

    def test_combined_two_distinct_passes(self):
        s = analyze(self.export(combined(), BOTH_DONE))
        self.assertEqual((s["stage"], s["visual"], s["trace_checks"]), ("coexist_events_only", "unverified", []))
        self.assertIsNone(s["cadence"])
        self.assertNotIn("coexist", signals(REPORT))
        for key, count, p95 in (("forward", 252, 8391), ("reverse", 253, 8412)):
            phase = s["coexist"][key]
            self.assertEqual((phase["flips"], phase["vblank_delta"], phase["cadence"]["p95_us"]), (240, count, p95))
        self.assertEqual(s["coexist"]["kgsl"], {"boot": True, "power_off_count": 1, "power_off_failures": 0})

    def test_combined_incomplete_or_conflicting(self):
        good = combined()
        for line in BOTH.splitlines(keepends=True):
            with self.subTest(missing=line):
                self.assertNotEqual(signals(combined(BOTH.replace(line, "", 1)))["stage"], "coexist_events_only")
        for report in (good + good, good + REPORT, good.replace("p95=8412", "p95=8413", 1),
                       good.replace("COEXIST READY", "COEXIST READY\nKMS-TEST: COEXIST READY", 1)):
            self.assertEqual(signals(report)["stage"], "multiple_or_conflicting_reports")
        for report in (good.split("=== dmesg")[1], good.replace("by 253", "by 254", 1),
                       good.replace("KMS-TEST: COEXIST FORWARD", "", 1),
                       good.replace("COEXIST FORWARD", "COEXIST REVERSE"),
                       good.replace("coexist open returned 0", "coexist open returned 1"),
                       good.replace("mmu 1", "mmu 0"), good.replace("0x43051401", "0x43051402"),
                       good.replace("n=239", "n=238"), good.replace("final_y=60", "final_y=2570"),
                       good.replace("by 252", "by 500"), good.replace("240 flips", "239 flips"),
                       good.replace("300 last=544", "228 last=472")):
            self.assertNotEqual(signals(report)["stage"], "coexist_events_only")

    def test_combined_checks_driver_evidence(self):
        old = "KGSL-STEP: GPU power off returned -5\n"
        self.assertEqual(signals(combined().replace(TRACE, old + TRACE))["stage"], "coexist_events_only")
        multi = combined(BOTH.replace("failed 1 1 0", "failed 1 2 0"), off=OFF + "\n" + OFF)
        self.assertEqual(signals(multi)["stage"], "coexist_events_only")
        for report in (combined(off=""), combined(boot=""), combined(off=OFF + "\n" + OFF),
                       combined() + OFF, combined().replace("failed 1 1 0", "failed 1 2 0")):
            self.assertEqual(signals(report)["stage"], "coexist_with_unresolved_checks")
        for report in (combined(off=old + OFF), combined() + old, combined() + "KGSL-STEP: fault reported by X",
                       combined() + "KMS-TEST: COEXIST WAIT TIMEOUT", combined() + "coexist READY HANGS"):
            self.assertEqual(signals(report)["stage"], "output_error")
        self.assertEqual(signals(combined() + "Kernel panic")["stage"], "crash")

    def test_combined_state_protection_and_redaction(self):
        for state in (None, DONE, BOTH_DONE + " limited report\n", BOTH_DONE.replace("state: done", "state: ready")):
            self.assertEqual(analyze(self.export(combined(), state))["stage"], "coexist_with_unresolved_checks")
        for value in ("coexist firmware check FAILED", "coexist board check FAILED", "coexist early script check FAILED"):
            folder = self.export(value, "state: done\n last result: " + value + "\n")
            self.assertTrue(analyze(folder)["state_valid"])
        report = combined().replace("commands 0", "commands 1") + "KGSL-STEP: private_marker address=abcdef1234\n"
        s = analyze(self.export(report, BOTH_DONE, {"pstore/private_marker.txt": "Kernel panic\n" + combined()}))
        self.assertNotIn("private_marker", json.dumps(s))
        self.assertNotIn("abcdef1234", json.dumps(s))
        self.assertTrue(s["previous_panic"])
        self.assertEqual(s["stage"], "coexist_with_unresolved_checks")
        s = analyze(self.export(combined(off=""), BOTH_DONE, {"pstore/console.txt": combined()}))
        self.assertEqual(s["coexist"]["kgsl"]["power_off_count"], 0)
        self.assertNotEqual(s["stage"], "coexist_events_only")

    def test_keep_reference_and_sde_separate(self):
        upstream = "HOUJI-MSM: trig=1 dma=2 len=8 addr_matches=1 lane=1 phy_err=0x88888 timeout=0 clk=1\n"
        s = signals(REPORT + upstream)
        self.assertEqual(s["trace_checks"], ["upstream_phy_err_nonzero"])
        self.assertEqual(s["stage"], UNCERTAIN)
        self.assertNotIn("phy_err_defined", dict(s["trace"])["trig"])
        ref = dict(s["trace"])["MSM trig"]
        self.assertEqual((ref["phy_err"], ref["phy_err_defined"], ref["phy_err_other"]), (0x88888, 0, 0x88888))
        both = signals(REPORT.replace("phy_err=0", "phy_err=0x99999") + upstream)
        self.assertEqual(both["trace_checks"], ["phy_err_nonzero", "upstream_phy_err_nonzero"])
        vendor = dict(both["trace"])["trig"]
        self.assertEqual((vendor["phy_err_defined"], vendor["phy_err_other"]), (0x11111, 0x88888))

    def test_flip_reference_errors(self):
        for msg in ("HOUJI-FLIP: vblank get failed crtc=45 rc=-22", "vblank event overflow",
                    "crtc-0 vblank enable failed: -5"):
            result = signals(REPORT + TIMING + "\n" + msg)
            self.assertEqual(result["stage"], "output_error")
            self.assertEqual(result["errors"]["vblank"], 1)

    def test_event_cadence(self):
        self.assertIsNone(signals(REPORT)["cadence"])
        for report in (REPORT + TIMING, TIMING + REPORT, TIMING + REPORT + TIMING):
            s = signals(report)
            self.assertEqual(s["stage"], "kms_events_only")
            self.assertEqual(s["cadence"]["gaps"], [0, 236, 2, 0, 1])
            self.assertEqual(s["cadence"]["p95_us"], 8391)
            self.assertEqual(s["cadence"]["extra_vblanks"], 5)
        for old, new in (("last=228", "last=227"), ("n=239", "n=238"), ("p50=8333", "p50=8220"),
                         ("back=0", "back=1"), ("1=236 2=2", "1=235 2=3"), ("bad_time=0", "bad_time=1"),
                         ("max=79.8", "max=28.9"), ("intervals us", "intervals unavailable")):
            self.assertEqual(signals(REPORT + TIMING.replace(old, new))["stage"], UNCERTAIN)
        self.assertIn("conflicting_cadence", signals(
            TIMING + REPORT + TIMING.replace("p50=8333", "p50=8334"))["trace_checks"])
        self.assertIn("incomplete_cadence", signals(REPORT + TIMING + TIMING)["trace_checks"])
        self.assertIn("invalid_cadence", signals(REPORT.replace("252", "240") + TIMING)["trace_checks"])

    def test_event_stats_single_and_standalone(self):
        self.assertNotIn("event_counters", signals(REPORT + TIMING)["cadence"])
        s = analyze(self.export(PROTECTION + ROUND + "=== dmesg\n" + TRACE + SAMPLE + ROUND))
        self.assertEqual((s["stage"], s["visual"]), ("kms_events_only", "unverified"))
        counters = s["cadence"]["event_counters"]
        self.assertEqual(counters, dict(start=4294967279, end=235, first=4294967280, last=228,
                                        first_change_flip=2, last_change_flip=240, same_seq_time=0,
                                        receipt_us=dict(n=239, min=7600, p50=8300, p95=8625, max=33000)))
        # Same one-source interface used by the VKMS serial checker.
        self.assertEqual(cadence(ROUND.replace("\n", "\r\n"), "", 252), (s["cadence"], None))
        jitter = signals(PROTECTION + "=== dmesg\n" + TRACE + ROUND.replace("max=33000", "max=90000"))
        self.assertEqual((jitter["stage"], jitter["visual"]), ("kms_events_only", "unverified"))

    def test_missing_and_conflicting_event_stats(self):
        legacy = ROUND.replace(EVENT, "")
        kernel = "=== dmesg\n" + TRACE + ROUND
        for broken in (legacy, ROUND.replace(EVENT, EVENT * 2), ROUND.replace(EVENT, "") + EVENT,
                       ROUND.replace(EVENT, EVENT[:-8] + "\n"), ROUND.replace("p95=8625", "p95=8626"),
                       ROUND.replace("max=33000", "max=33000 PRIVATE_MARKER")):
            s = signals(broken + kernel)
            self.assertEqual(s["stage"], UNCERTAIN)
            self.assertNotIn("PRIVATE_MARKER", json.dumps(s))
        self.assertEqual(signals("=== dmesg\n" + TRACE + SAMPLE + legacy)["stage"], UNCERTAIN)
        for old, new in [("start=4294967279", "start=4294967296"), ("end=235", "end=236"),
                         ("4294967279 end=235", "4294967281 end=237"),
                         ("4294967279 end=235", "4294967271 end=227"),
                         ("first_change_flip=2", "first_change_flip=3"), ("flip=240", "flip=239"),
                         ("same_seq_time=0", "same_seq_time=1"), ("receipt_us n=239", "receipt_us n=238"),
                         ("min=7600", "min=8301"), ("p95=8625", "p95=8299"), ("max=33000", "max=8624"),
                         ("max=33000", "max=900000"), ("min=7600", "min=-1"), ("end=235", "end=" + "9"*5000)]:
            with self.subTest(field=old):
                self.assertEqual(signals(kernel.replace(old, new))["stage"], UNCERTAIN)

    def test_stale_event_metadata(self):
        row = (EVENT.replace("4294967279 end=235", "364 end=605").replace("last_change_flip=240", "last_change_flip=2")
               .replace("same_seq_time=0", "same_seq_time=238"))
        log = BEGIN + END.splitlines()[0].replace("252", "241") + "\n" + TIMING.splitlines()[0] + "\n" + row
        log += """KMS-TEST: DRM sequence first=364 last=365 delta 0=238 1=1 2=0 3=0 4+=0 back=0 outside=0 extra_vblanks=0
KMS-TEST: DRM intervals us n=1 mean=8310.0 min=8310 p50=8310 p95=8310 max=8310 bad_time=238
KMS-TEST: DRM sequence or timestamp check FAILED
HOUJI-SDE: display test FAILED
"""
        s = signals(log)
        self.assertEqual((s["stage"], s["visual"]), ("output_error", "unverified"))
        self.assertIn("invalid_cadence", s["trace_checks"])
        self.assertEqual(s["cadence"]["event_counters"]["same_seq_time"], 238)
        self.assertIn("invalid_event_counters", signals(log.replace("bad_time=238", "bad_time=237"))["trace_checks"])
        frozen = (log.replace("last=365 delta 0=238 1=1", "last=364 delta 0=239 1=0")
                  .replace("change_flip=2", "change_flip=0").replace("same_seq_time=238", "same_seq_time=239")
                  .replace("us n=1 mean=8310.0 min=8310 p50=8310 p95=8310 max=8310 bad_time=238",
                           "unavailable, bad_time=239"))
        s = signals(frozen)
        self.assertEqual(s["stage"], "output_error")
        self.assertIsNone(s["cadence"]["mean_us"])
        self.assertEqual(s["cadence"]["event_counters"]["same_seq_time"], 239)

    def test_two_event_windows(self):
        rows = measured(BOTH)
        report = combined(rows)
        s = analyze(self.export(report, BOTH_DONE))
        self.assertEqual((s["stage"], s["visual"]), ("coexist_events_only", "unverified"))
        for key, p95 in (("forward", 8625), ("reverse", 8750)):
            counters = s["coexist"][key]["cadence"]["event_counters"]
            self.assertEqual(counters["receipt_us"]["p95"], p95)
        self.assertEqual(signals(report.replace("p95=8750", "p95=8751", 1))["stage"],
                         "multiple_or_conflicting_reports")
        for bad in (rows.replace(EVENT, ""), rows.replace(SECOND, ""), rows.replace(SECOND, EVENT),
                    rows.replace(EVENT, EVENT * 2), rows + SECOND, rows.replace("end=552", "end=553")):
            self.assertNotEqual(signals(combined(bad))["stage"], "coexist_events_only")
        rollback = rows.replace("299 end=552", "234 end=487").replace("300 last=544", "235 last=479")
        self.assertIn("coexist_counter_discontinuity", signals(combined(rollback))["trace_checks"])
        self.assertEqual(signals(report + "HOUJI-FLIP: vblank get failed")["stage"], "output_error")

    def test_retained_and_collapsed_bus(self):
        evidence = """HOUJI-MSM: first-transfer done=1 int=2 ctrl=0x1f5 status=0 fifo=0
HOUJI-MSM: trig=0x80001004 dma=0x14 len=8 addr_matches=1 lane=0 phy_err=0 timeout=0 clk=1
HOUJI-MSM: path clk_status=1 dma_fifo=0 vbif=4
HOUJI-MSM: CCF Hz byte=1 intf=2 pixel=3 esc=4
HOUJI-VBIF: 0 suspend req=0 ack=0 clk=0 -> req=0x1 ack=0x1 clk=0x1 rc=0
HOUJI-VBIF: 0 resume req=0x1 ack=0x1 clk=0x1 -> req=0 ack=0 clk=0 rc=0
HOUJI-DSI: before-kick status=0 int=2 fifo=0
HOUJI-DSI: path clk_status=1 dma_fifo=0x110000 vbif=7
HOUJI-DSI: fetch dma_domain=1 sg_match=1 page_match=-1 mnoc_ib=123 ebi_ib=456 reg_vote=1
HOUJI-DSI: first-complete irq=42 isr=1 done=1 mask=0 int=0 ctrl=3 status=0 fifo=4
"""
        for req in (0, 1):
            sample = evidence.replace("resume req=0x1 ack=0x1 clk=0x1", f"resume req={req:#x} ack={req:#x} clk={req:#x}")
            s = signals(REPORT + sample)
            self.assertEqual(s["trace_checks"], [])
            t = dict(s["trace"])
            self.assertEqual(t["VBIF resume"]["pre_ack"], req)
            self.assertEqual(t["VBIF resume"]["ack"], 0)
            self.assertEqual(t["MSM trig"]["len"], 8)
            self.assertEqual(t["fetch"]["page_match"], -1)
        for old, new, flag in [("page_match=-1", "page_match=0", "page_match_zero"),
                               ("done=1 int=2", "done=0 int=2", "upstream_not_completed"),
                               ("-> req=0 ack=0", "-> req=0 ack=0x1", "vbif_state_mismatch")]:
            self.assertIn(flag, signals(REPORT + evidence.replace(old, new))["trace_checks"])

    def test_bus_faults_preclude_pass(self):
        for fault in ("houji VBIF suspend failed: -16", "houji VBIF resume failed: -110",
                      "HOUJI-VBIF: 0 busy req=0x1 ack=0 clk=0",
                      "HOUJI-VBIF: 0 resume req=0x1 ack=0x1 clk=0x1 -> req=0 ack=0x1 clk=0x1 rc=-110"):
            s = signals(REPORT + fault)
            self.assertEqual(s["stage"], "command_or_link_error")
            self.assertIn("vbif", s["errors"])

    def export(self, report=REPORT, state=DONE, extra=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        folder = Path(directory.name)
        files = {"report.txt": report, "state-done.txt": state, **(extra or {})}
        for name, data in files.items():
            if data is not None:
                path = folder / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data.replace("\n", "\r\n").encode())
        return folder

    def test_b21_reset_gpio(self):
        error = "panel-xiaomi-n3: Failed to get reset GPIO\n"
        for copy in ("", error):
            s = analyze(self.export("=== deferred probe\n" + error + "=== dmesg\n" + copy, None))
            self.assertEqual(s["stage"], "upstream_panel_reset")
            self.assertEqual(s["errors"], {"reset_gpio": 1})

    def test_b22_crash_then_review(self):
        boot = "HOUJI-SDE: display test START\nHOUJI-SDE: unbinding the upstream display driver\n"
        panic = boot + "WARNING: at update_lru+0x1\nKernel panic - not syncing: Oops: Fatal exception\n"
        s = analyze(self.export(PROTECTION + "=== dmesg\n", None, {
            "state-review.txt": "state: review\n", "pstore/pmsg-ramoops-0.txt": boot,
            "pstore/console-ramoops-0.txt": panic, "pstore/dmesg-ramoops-1.txt": panic}))
        self.assertEqual(s["previous_stages"], ["crash", "handoff_incomplete"])
        self.assertTrue(s["previous_panic"])
        self.assertEqual((s["warnings"], s["errors"], s["stage"]), ({}, {}, "no_test_start"))
        self.assertEqual(signals(panic)["stage"], "crash")

    def test_b23_dma_and_te(self):
        warnings = "".join(f"WARNING: test at {site}+0x1\n" for site in
                           ["update_lru", "update_lru", "devm_mipi_dsi_detach", "__setup_irq"])
        end = "KMS-TEST: flip 0 FAILED: no event within 2 s\nHOUJI-SDE: display test FAILED\n"
        report = PROTECTION + BEGIN + end + "=== dmesg\n" + BEGIN + warnings
        report += "Command transfer failed\n" * 28 + "TE check failed\nwr_ptr_irq wait failed\n" + end
        s = analyze(self.export(report, "state: done\n last result: display test FAILED\n"))
        self.assertEqual(s["stage"], "command_or_link_error")
        self.assertEqual(s["first_failed_flip"], 0)
        self.assertEqual(s["errors"], {"dma_timeout": 28, "te": 1, "wr_ptr": 1})
        self.assertEqual(s["warnings"], {"update_lru": 2, "devm_mipi_dsi_detach": 1, "__setup_irq": 1})

    def test_b24_async_irq_and_optional_clocks(self):
        # The first IRQ can lag the kick; pre-enable clock rates may be zero.
        msg = "DSI_PLL_0: slave PLL unavilable, assuming standalone config\n"
        s = analyze(self.export(BEGIN + END + REPORT + msg))
        self.assertEqual((s["stage"], s["visual"]), ("kms_events_only", "unverified"))
        self.assertEqual((s["flips"], s["vblank_delta"], s["trace_checks"]), (240, 252, []))
        self.assertEqual(dict(s["trace"])["pll0"]["cfg0"], 10)
        self.assertEqual(dict(s["trace"])["parent routed DSI0"], {"irq": 42})

    def test_trace_suspicions_are_not_root_causes(self):
        for original, replacement, flag in [
            ("lock=1", "lock=0", "lock_zero"), ("addr_matches=1", "addr_matches=0", "addr_matches_zero"),
            ("errors=0", "errors=0x8000000000000000", "errors_nonzero"),
            ("phy_err=0", "phy_err=2", "phy_err_nonzero"), ("timeout=0", "timeout=8", "timeout_nonzero"),
            ("to irq=42", "to irq=41", "irq_mismatch"), ("irq=42", "irq=-1", "invalid_irq"),
            ("isr=0", "isr=?", "incomplete_record"), ("first ISR", "other", "incomplete_trace")]:
            with self.subTest(flag=flag):
                s = signals(REPORT.replace(original, replacement))
                self.assertEqual(s["stage"], UNCERTAIN)
                self.assertIn(flag, s["trace_checks"])
                self.assertFalse(s["errors"])

    def test_hard_errors_override_flip_events(self):
        for msg, key in [
            ("HOUJI-DSI: first-timeout irq=42 isr=0 done=0", "wait_timeout"),
            ("dma_tx done but irq not triggered", "missed_irq"), ("failed to map local GEM pages", "mapping"),
            ("arm-smmu: Unhandled context fault", "iommu"), ("DSI_PLL_0: lock failed", "pll")]:
            with self.subTest(key=key):
                s = signals(REPORT + msg)
                self.assertEqual(s["stage"], "command_or_link_error")
                self.assertEqual(s["errors"], {key: 1})
        for msg in ["esd check failed report PANEL_DEAD", "TE request_irq failed", "kmstest HANGS",
                    "KMS-TEST: flip 3 FAILED", "KMS-TEST: the vblank counter does not fit FAILED"]:
            self.assertEqual(signals(REPORT + msg)["stage"], "output_error")

    def test_progress_and_counter_validation(self):
        self.assertEqual(signals(BEGIN.splitlines()[0])["stage"], "handoff_incomplete")
        self.assertEqual(signals(BEGIN.split("KMS-TEST:")[0])["stage"], "vendor_card_unconfirmed")
        for old, new in [("240 flips", "239 flips"), ("by 252", "by -1"), ("by 252", "by 238"),
                         ("by 252", "by 500"), ("KMS events PASSED", ""), ("KMS-TEST: PASSED:", "")]:
            self.assertEqual(signals(REPORT.replace(old, new))["stage"], "insufficient_evidence")

    def test_incomplete_or_conflicting_state(self):
        for state in [None, "", "state: done\n", DONE.replace("state: done", "state: review"),
                      DONE.replace("KMS events PASSED", "display test FAILED"),
                      DONE.replace("a display device exists", "NO display device")]:
            s = analyze(self.export(state=state))
            self.assertFalse(s["state_valid"])
            self.assertEqual(s["stage"], UNCERTAIN)
        self.assertEqual(analyze(self.export(extra={"state-ready.txt": "state: ready\n"}))["stage"], UNCERTAIN)

    def test_protection_and_warnings(self):
        for report in [REPORT.replace(PROTECTION, ""), REPORT.replace("disks 6", "disks 5"),
                       REPORT.replace("commands 0", "commands 1"), REPORT + "WARNING: unknown\n"]:
            self.assertEqual(analyze(self.export(report))["stage"], UNCERTAIN)

    def test_stale_pstore_even_on_legacy_small_disk(self):
        s = analyze(self.export(extra={"console-ramoops-0.txt": "Kernel panic\nCommand transfer failed\n"}))
        self.assertTrue(s["previous_panic"])
        self.assertEqual(s["errors"], {})
        self.assertEqual(s["stage"], "kms_events_only")

    def test_partial_or_concatenated_reports(self):
        self.assertEqual(signals(BEGIN + "=== dmesg\n" + END)["stage"], "insufficient_evidence")
        self.assertEqual(signals(REPORT + REPORT)["stage"], "multiple_or_conflicting_reports")
        self.assertEqual(signals(BEGIN + END.replace("252", "253") + REPORT)["stage"],
                         "multiple_or_conflicting_reports")

    def test_cli_independent_results_and_privacy(self):
        private = "PRIVATE_MARKER"
        log = REPORT + f"WARNING: at {private}+0x1\nHOUJI-DSI: first ISR status=1 errors=0 payload={private}\n"
        a = self.export(log, extra={f"pstore/{private}.txt": "Kernel panic\n"})
        b = self.export()
        args = [sys.executable, "-B", str(Path(__file__).with_name("analyze.py")), a, a / private, b]
        r = subprocess.run(args, capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, "")
        self.assertNotIn(private, r.stdout)
        rows = [json.loads(line) for line in r.stdout.splitlines()]
        self.assertEqual([s["stage"] for s in rows], [UNCERTAIN, "report_unavailable", "kms_events_only"])
        self.assertEqual(rows[0]["warnings"], {"unclassified": 1})
        self.assertFalse(rows[2]["previous_panic"])


if __name__ == "__main__":
    unittest.main()
