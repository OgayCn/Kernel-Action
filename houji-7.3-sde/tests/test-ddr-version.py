#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the CRTC capability helper with synthetic OF memory nodes."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

source = (Path(sys.argv[1])/"msm/sde/sde_crtc.c").read_text(encoding="utf8")
helper, = re.findall(r"^static void houji_crtc_add_ddr_version\([^;]*?\n\{.*?^\}", source, re.S | re.M)
assert source.count("houji_crtc_add_ddr_version(info);") == 1
assert "of_fdt_get_ddrtype" not in source and source.count('"DDR version"') == 3
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    (out/"ddr-version.inc").write_text(helper + "\n", encoding="utf8")
    exe = out/("test.exe" if os.name == "nt" else "test")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-Wall", "-Werror",
                    "-O1", "-UNDEBUG", "-I", tmp, str(Path(__file__).with_suffix(".c")),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
