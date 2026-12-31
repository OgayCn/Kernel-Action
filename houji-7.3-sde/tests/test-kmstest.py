#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Test the image and event helpers without a DRM device or DRM headers."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

tests = Path(__file__).resolve().parent
source = (tests.parent / "diag/kmstest.c").read_text(encoding="utf-8")
code = []
for pattern in (r"^#define FLIPS .*$", r"^#define LINE_HEIGHT .*$",
                r"^struct buf \{.*?^\};"):
    flags = re.M | (re.S if "struct" in pattern else 0)
    code.append(re.search(pattern, source, flags)[0])
for name in ("make_rows", "background", "move_line", "completion", "compare_us", "cadence"):
    definition = rf"^static (?:int|void) {name}\([^;{{]*\)\s*\{{.*?^\}}"
    code.append(re.search(definition, source, re.M | re.S)[0])

with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "kmstest.inc").write_text("\n".join(code) + "\n", encoding="utf-8")
    exe = Path(tmp) / ("kmstest.exe" if os.name == "nt" else "kmstest")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O2",
                    "-Wall", "-Werror", "-I", tmp, str(tests / "kmstest-host.c"),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=30)
