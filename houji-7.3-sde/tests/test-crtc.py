#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay CRTC enable, disable and destruction using the patched callbacks."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

msm = Path(sys.argv[1]) / "msm"
power = (msm / "sde_power_handle.c").read_text(encoding="utf-8")
crtc = (msm / "sde/sde_crtc.c").read_text(encoding="utf-8")
header = (msm / "sde_power_handle.h").read_text(encoding="utf-8")


def function(source, name):
    # Include both signatures for sde_crtc_enable. The host selects the 7.3 one.
    start = rf"^(?:static )?(?:int |void |struct sde_power_event \*){name}\("
    if name == "sde_crtc_enable":
        start = r"^#if \(LINUX_VERSION_CODE >= KERNEL_VERSION\(5, 15, 0\)\)\n" + start
    match = re.search(start + r"[^;{]*\{.*?^\}", source, re.M | re.S)
    if not match:
        raise ValueError(f"Missing definition of {name}")
    return match[0]


code = re.findall(r"^#define SDE_POWER_EVENT_.*", header, re.M)
for op in ("register", "unregister"):
    code.append(function(power, f"sde_power_handle_{op}_event"))
for fn in ("_sde_crtc_unregister_power_event", "sde_crtc_destroy",
           "sde_crtc_post_init", "sde_crtc_vblank_notify",
           "sde_crtc_handle_power_event", "sde_crtc_disable", "sde_crtc_enable"):
    code.append(function(crtc, fn))

with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "crtc.inc").write_text("\n".join(code) + "\n", encoding="utf-8")
    exe = Path(tmp) / ("crtc.exe" if os.name == "nt" else "crtc")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1",
                    "-Wall", "-Werror", "-I", tmp, str(Path(__file__).with_name("crtc.c")),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
