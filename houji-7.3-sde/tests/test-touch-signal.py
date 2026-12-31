#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the timed app with synthetic reads, and check its only permitted outputs."""
from pathlib import Path
import os
import re
import runpy
import shlex
import shutil
import subprocess
import tempfile

here = Path(__file__).resolve().parent
diag = here.parent / "diag"
module = runpy.run_path(str(diag / "analyze.py"))
program = (diag / "touch-signal.c").read_text(encoding="utf-8")
assert "O_WRONLY" not in program and "/dev/input" not in program
program = re.sub(r'^#include <.*?>\n', '', program, flags=re.M)
program = re.sub(r"^static int64_t clock_ns\(void\)\n\{.*?^\}", "", program, flags=re.M | re.S)
shell = Path(os.environ["ProgramFiles"]) / "Git/bin/bash.exe" if os.name == "nt" else shutil.which("sh")
script = (diag / "touch.sh").read_text(encoding="utf-8")
cases = {
    "positive": "sparse_change_in_both_windows", "negative": "sparse_change_in_both_windows",
    "noise": "inconclusive", "single-spike": "inconclusive",
    "wide": "broad_or_common_change", "global": "broad_or_common_change",
    "stuck": "unstable_rest", "idle": "unstable_rest",
    "dimensions": "stream_unverified", "damaged": "stream_unverified",
    "skip": "stream_unverified", "late": "stream_unverified", "truncated": "stream_unverified",
    "silent": "incomplete", "absent": None, "disconnected": None, "overflow": None,
}
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    pure = root / ("paired.exe" if os.name == "nt" else "paired")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O2", "-Wall", "-Werror",
                    "-I", str(diag), str(here / "touch-pair.c"), "-lm", "-o", str(pure)], check=True)
    subprocess.run([pure], check=True, timeout=20)
    (root / "timed.inc").write_bytes(program.encode())
    (root / "windows.sh").write_bytes((script + "\ntouch_deltas\n").encode())
    exe = root / ("synthetic.exe" if os.name == "nt" else "synthetic")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O2", "-Wall", "-Werror",
                    "-I", tmp, "-I", str(diag), str(here / "touch-signal-fixture.c"), "-o", str(exe)], check=True)
    trials = {}
    for name, expected in cases.items():
        p = subprocess.run([exe, name], capture_output=True, text=True, check=True, timeout=10)
        assert not p.stderr and len(p.stdout) < 1600
        if expected is None:
            assert "LEVEL:" not in p.stdout
            continue
        counters, mark, evidence = p.stdout.partition("PAIR:")
        pairs, label, rest = (mark + evidence).partition("LEVEL:")
        assert label and mark and counters.count("\n") == 4
        assert all(x.startswith("PAIR: ") for x in pairs.splitlines())
        windows = subprocess.run([shell, "windows.sh"], cwd=tmp, input=counters, capture_output=True,
                                 text=True, check=True, timeout=12,
                                 env={**os.environ, "LC_ALL": "C", "BASH_ENV": ""})
        assert not windows.stderr
        log = (label + rest + "TOUCH-TEST: coexist preflight v1\n" + windows.stdout +
               "== 90.00 display test START 7.3.6\n== 92.31 display test FAILED\n=== dmesg\n")
        result = module["signals"](log)["touch_levels"]
        assert result["status"] == expected, (name, result)
        trials[name] = pairs + log.partition("== 90.00")[0]
        (root / (name + ".counts")).write_text(counters, newline="\n")
        (root / (name + ".sums")).write_text(mark + evidence, newline="\n")
        if name == "positive":
            assert result["contacts"] == "unverified"
            for bad in (log + log, log.replace("LEVEL: rest2", "LEVEL: rest3"),
                        log.replace("peak=", "pos=", 1), log.replace("read=", "read=99"),
                        log.replace("frames=250", "frames=10"), log.replace("peak=", "peak=99"),
                        log.replace("LEVEL: v1", "arbitrary words\nLEVEL: v1\nLEVEL: v1"),
                        "LEVEL: unavailable\n" + log, log.replace("train=250", "train=1")):
                assert bad != log and module["signals"](bad)["touch_levels"]["status"] == "incomplete"
    # Reuse the production shell, including the separation of the two output
    # descriptors. A failed first trial must not start an active trial.
    mock = r"""
H=/houji
G=report
sleep() { test "$1" = 4; }
limited() {
    test "$1" = 26 && test "$2" = /houji/tcmtest || return 6
    case "$3" in
        --watch) group="$quiet";;
        --press) group="$active";;
        *) return 7;;
    esac
    echo "$3" >>order
    test "$group" != fail || return 1
    cat "$group.counts" && cat "$group.sums" >&4
}
: >report
: >order
touch_signal
"""
    (root / "dual.sh").write_bytes((script.replace("/tmp/tcm-", "./tcm-") + mock).encode())
    end = "== 90.00 display test START 7.3.6\n== 92.31 display test FAILED\n=== dmesg\n"
    def status(log):
        return module["signals"](log)["touch_comparison"]["status"]

    for quiet, active, outcome in (
            ("noise", "positive", "reversible_change_in_both_windows"),
            ("noise", "negative", "reversible_change_in_both_windows"),
            ("positive", "negative", "control_not_quiet"),
            ("noise", "noise", "inconclusive"),
            ("noise", "wide", "distributed_or_persistent_change"),
            ("noise", "stuck", "distributed_or_persistent_change"),
            ("damaged", "positive", "incomplete"), ("noise", "skip", "incomplete"),
            ("fail", "positive", "incomplete"), ("noise", "fail", "incomplete")):
        replay = subprocess.run([shell, "dual.sh"], cwd=tmp, capture_output=True, text=True, check=True,
                                env={**os.environ, "LC_ALL": "C", "BASH_ENV": "", "quiet": quiet, "active": active},
                                timeout=10)
        assert not replay.stderr and "PAIR:" not in replay.stdout
        assert (root / "order").read_text().splitlines() == ["--watch"] + ([] if quiet == "fail" else ["--press"])
        log = (root / "report").read_text() + end
        assert status(log) == outcome, (quiet, active, status(log), log)
        if active == "positive" and quiet == "noise":
            assert log.endswith(trials[active] + end)
            for bad in (log + log, log.replace("QL: idle", "QL: shifted"),
                        log.replace("QP: single", "QP: double"), log.replace("pair=4", "pair=5"),
                        log.replace("pre=0", "pre=16", 1), log.replace("SENSOR:", "SENSOR:\nSENSOR:"),
                        log.replace("pre=0", "pre=12", 1), log.replace("off=1", "off=2"),
                        log.replace("pair=4", "pair=0"), log.replace("pair=0", "pair=1"),
                        log.replace("QT:", "TOUCH-TEST:"), log + "PAIR: duplicate\n",
                        log.replace("PAIR: double", "PAIR: single"),
                        log.replace("LEVEL: single", "other\nLEVEL: single")):
                assert bad != log and status(bad) == "incomplete", bad
    print("PASS: 10 paired controls, independent press/release evidence, no cross-trial stitching")
print(f"PASS: {len(cases)} timed HTRF scenarios, rest controls, counter wrap and malformed summaries")
