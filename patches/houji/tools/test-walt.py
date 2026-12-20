#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Synthetic records only. Run with python test-walt.py."""
from io import StringIO
import json
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("extract-walt.py")
summarize = run_path(str(SCRIPT))["summarize"]
DS = "WALT-BUG on CPU 5 task ds=153 is higher than cra=61"
PDS = "WALT-BUG on CPU 5 task pds=7 is higher than pds_sum=2"
ZERO = "Task: swapper/5-0"
USER = "Task: private-name-859"
CPU = "task_thread_info(p)->cpu=5"
START = "============ WALT RQ DUMP START =============="
END = "============ WALT RQ DUMP END =============="
BUG = "kernel BUG at kernel/sched/walt/walt.c:440!"
TAG = "[   58.864123][   T55] "


def sample(*rows):
    return summarize(StringIO("".join(TAG + row + "\n" for row in rows)))


class TestWalt(unittest.TestCase):
    def test_first_task_before_rq_dump(self):
        report = sample(DS, ZERO, "READ_ONCE(p->__state)=0", CPU, START,
                        "CPU:5 nr_running:1 current: 55 (migration/5)", USER, CPU, END, BUG)
        self.assertEqual(report["alerts"], [dict(kind="ds", reporting_cpu=5, ds=153,
                                                 cra=61, target_pid_zero=True, task_cpu=5)])
        self.assertEqual(report["walt_bug_sites"], 1)

    def test_normal_task_and_private_text(self):
        report = sample(PDS, USER, CPU, START, ZERO, CPU, END)
        alert, = report["alerts"]
        self.assertEqual((alert["kind"], alert["pds"], alert["pds_sum"]), ("pds", 7, 2))
        self.assertIs(alert["target_pid_zero"], False)
        self.assertNotIn("private", json.dumps(report))
        self.assertNotIn("859", json.dumps(report))

    def test_wrong_rq(self):
        msg = "WALT-BUG on CPU 2 task private-name(859) not on rq 5"
        alert, = sample(msg, USER, CPU, START)["alerts"]
        self.assertEqual(alert, dict(kind="wrong_rq", reporting_cpu=2, rq_cpu=5,
                                     task_cpu=5, target_pid_zero=False))

    def test_missing_or_ambiguous(self):
        for lines in [(START, ZERO, CPU), (ZERO, CPU), (USER, ZERO, CPU, START),
                      (ZERO, CPU, CPU, START), (ZERO, BUG, CPU, START),
                      (ZERO, CPU, "Linux version test", START),
                      (ZERO, "x" * 65537, CPU, START), (ZERO, START),
                      (ZERO, CPU, "CPU:4 nr_running:0 current: 0", START),
                      (ZERO, CPU, *(["other"] * 128), START)]:
            with self.subTest(length=len(lines)):
                alert, = sample(DS, *lines)["alerts"]
                self.assertIsNone(alert["target_pid_zero"])
                self.assertIsNone(alert["task_cpu"])

    def test_separate_alerts(self):
        first, second = sample(DS, ZERO, CPU, PDS, USER, CPU, START)["alerts"]
        self.assertIsNone(first["target_pid_zero"])
        self.assertIs(second["target_pid_zero"], False)

    def test_origin_and_clock(self):
        for other in ("[  58.864123][   T22] ", "[  61.333333][   T55] ",
                      "[   1.000001][   T55] ", ""):
            rows = [TAG + DS, other + ZERO, TAG + CPU, TAG + START]
            alert, = summarize(StringIO("\n".join(rows)))["alerts"]
            self.assertIsNone(alert["target_pid_zero"])

    def test_stack_does_not_name_the_victim(self):
        frames = ["Call trace:", " fixup_cumulative_runnable_avg+0x1/0x4 [sched_walt]",
                  " android_rvh_dequeue_task+0x2/0x4", " dequeue_task+0x3/0x4",
                  " deactivate_task+0x2/0x4", " drain_rq_cpu_stop+0x3/0x4"]
        report = sample(BUG, "CPU: 5 PID: 55 Comm: migration/5", *frames)
        self.assertTrue(report["drain_stack_seen"])
        self.assertFalse(report["alerts"])
        self.assertFalse(sample(*frames[:3], "Call trace:", *frames[3:])["drain_stack_seen"])

    def test_limits_and_unknown_format(self):
        report = sample("WALT-BUG other private text", *([DS] * 33))
        self.assertEqual(len(report["alerts"]), 32)
        self.assertEqual(report["other_or_excess_alerts"], 2)
        self.assertNotIn("private", json.dumps(report))

    def test_cli_unicode(self):
        with tempfile.TemporaryDirectory() as root:
            for enc in ("utf-8", "utf-8-sig", "utf-16"):
                path = Path(root, "private.txt")
                path.write_bytes("\r\n".join((DS, ZERO, CPU, START)).encode(enc))
                data = subprocess.check_output([sys.executable, str(SCRIPT), str(path)])
                self.assertNotIn(b"private", data)
                self.assertIs(json.loads(data)["alerts"][0]["target_pid_zero"], True)


if __name__ == "__main__":
    unittest.main()
