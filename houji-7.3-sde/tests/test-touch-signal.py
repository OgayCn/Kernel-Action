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
    (root / "timed.inc").write_bytes(program.encode())
    (root / "windows.sh").write_bytes((script + "\ntouch_deltas\n").encode())
    exe = root / ("synthetic.exe" if os.name == "nt" else "synthetic")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O2", "-Wall", "-Werror",
                    "-I", tmp, "-I", str(diag), str(here / "touch-signal-fixture.c"), "-o", str(exe)], check=True)
    for name, expected in cases.items():
        p = subprocess.run([exe, name], capture_output=True, text=True, check=True, timeout=10)
        assert not p.stderr and len(p.stdout) < 1600
        if expected is None:
            assert "LEVEL:" not in p.stdout
            continue
        counters, label, rest = p.stdout.partition("LEVEL:")
        assert label and counters.count("\n") == 4
        windows = subprocess.run([shell, "windows.sh"], cwd=tmp, input=counters, capture_output=True,
                                 text=True, check=True, timeout=12,
                                 env={**os.environ, "LC_ALL": "C", "BASH_ENV": ""})
        assert not windows.stderr
        log = (label + rest + "TOUCH-TEST: coexist preflight v1\n" + windows.stdout +
               "== 90.00 display test START 7.3.6\n== 92.31 display test FAILED\n=== dmesg\n")
        result = module["signals"](log)["touch_levels"]
        assert result["status"] == expected, (name, result)
        if name == "positive":
            assert result["contacts"] == "unverified"
            for bad in (log + log, log.replace("LEVEL: rest2", "LEVEL: rest3"),
                        log.replace("peak=", "pos=", 1), log.replace("read=", "read=99"),
                        log.replace("frames=250", "frames=10"), log.replace("peak=", "peak=99"),
                        log.replace("LEVEL: v1", "arbitrary words\nLEVEL: v1\nLEVEL: v1"),
                        "LEVEL: unavailable\n" + log, log.replace("train=250", "train=1")):
                assert bad != log and module["signals"](bad)["touch_levels"]["status"] == "incomplete"
print(f"PASS: {len(cases)} timed HTRF scenarios, rest controls, counter wrap and malformed summaries")
