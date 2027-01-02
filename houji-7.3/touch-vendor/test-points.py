#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the staged driver report path, including the actual N3 point layout."""
from pathlib import Path
import os
import re
import shlex
import subprocess
import sys
import tempfile

src = (Path(sys.argv[1]) / "xiaomi/xiaomi_touch_device.c").read_text(encoding="utf8")
types = src[src.index("typedef enum {"):src.index("static struct input_dev *input_devs")]
bitmap, = re.findall(r"^static unsigned long finger_report_point_bitmap.*?;", src, re.M)
report = src[src.index("static struct input_dev *report_finger_event"):src.index("static struct input_dev *report_stylus_event")]
batch, = re.findall(r"^int report_touch_event\(.*?^\}", src, re.M | re.S)
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    (d / "report.inc").write_text("\n".join((types, bitmap, report, batch)), encoding="utf8")
    out = d / ("report.exe" if os.name == "nt" else "report")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-Wall", "-Werror",
                    "-O2", "-UNDEBUG", "-I", td, str(Path(__file__).with_suffix(".c")),
                    "-o", str(out)], check=True)
    subprocess.run([str(out)], check=True, timeout=10)
