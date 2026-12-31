#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the paired CRTC timeline view and the actual fence signal code on the host."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
src = Path(sys.argv[1]) / "msm/sde"
crtc = (src / "sde_crtc.c").read_text(encoding="utf-8")
fence = (src / "sde_fence.c").read_text(encoding="utf-8")
assert 'debugfs_create_file("cmd_timelines", 0400' in crtc
assert "DEFINE_SHOW_ATTRIBUTE(sde_cmd_timelines)" in crtc
for name in ("fps", "fence"):
    ops = crtc.split(f"debugfs_{name}_fops = {{", 1)[1].split("};", 1)[0]
    assert "single_release" in ops
snapshot = crtc[crtc.index("struct sde_cmd_counts {"):crtc.index("DEFINE_SHOW_ATTRIBUTE(sde_cmd_timelines)")]
assert all(field not in snapshot for field in ("plane", "input_fence", "fence_list", "fence_status"))
signal, = re.findall(r"^void sde_fence_signal\(.*?^\}", fence, re.S | re.M)
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "timelines.inc").write_text(snapshot + signal + "\n", encoding="utf-8")
    exe = Path(tmp) / ("timelines.exe" if os.name == "nt" else "timelines")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1", "-Wall",
                    "-Werror", "-UNDEBUG", "-I", tmp, str(here / "timelines.c"),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
