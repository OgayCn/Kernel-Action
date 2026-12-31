#!/usr/bin/env python3
"""Synthetic DISPLAY-DIAG regression tests. Run with python3 -B test-analyze.py."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from analyze import analyze, signals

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


class TestDisplay(unittest.TestCase):
    def test_keep_reference_and_sde_separate(self):
        upstream = "HOUJI-MSM: trig=1 dma=2 len=8 addr_matches=1 lane=1 phy_err=0x88888 timeout=0 clk=1\n"
        s = signals(REPORT + upstream)
        self.assertEqual(s["trace_checks"], ["upstream_phy_err_nonzero"])
        self.assertEqual(s["stage"], UNCERTAIN)
        both = signals(REPORT.replace("phy_err=0", "phy_err=1") + upstream)
        self.assertEqual(both["trace_checks"], ["phy_err_nonzero", "upstream_phy_err_nonzero"])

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
