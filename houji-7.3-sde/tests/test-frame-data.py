#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the patched SDE frame-data implementation against host callbacks."""
from pathlib import Path
import re
import os
import shlex
import sys
import subprocess
import tempfile

s = Path(sys.argv[1])/"msm"
gem = (s/"msm_gem.c").read_text(encoding="utf8")
crtc = (s/"sde/sde_crtc.c").read_text(encoding="utf8")
h = (s/"sde/sde_crtc.h").read_text(encoding="utf8")
abi = (s.parent/"include/uapi/display/drm/sde_drm.h").read_text(encoding="utf8")


def extract(source, pattern):
    result, = re.findall(pattern, source, re.M | re.S)
    return result+"\n"


parts = [extract(abi, r"^#define SDE_FRAME_DATA_BUFFER_MAX[^\n]+"),
         extract(abi, r"^struct sde_drm_frame_data_buffers_ctrl \{.*?^\};"),
         extract(abi, r"^struct sde_drm_frame_data_buf \{.*?^\};"),
         extract(h, r"^struct sde_frame_data_buffer \{.*?^\};"),
         extract(h, r"^struct sde_frame_data \{.*?^\};")]
code = [extract(gem, r"^#define GUARD_BYTES[^\n]+"),
        extract(gem, r"^void msm_gem_put_buffer\(.*?^\}"),
        extract(gem, r"^int msm_gem_get_buffer\(.*?^\}"),
        extract(crtc, r"^static void sde_frame_buffer_release\(.*?^void sde_crtc_get_frame_data\(.*?^\}")]
assert "ret = _sde_crtc_set_frame_data_buffers(" in crtc
assert "spin_lock_init(&sde_crtc->frame_data_lock);" in crtc
assert "sde_crtc_clear_frame_data(sde_crtc);" in extract(crtc, r"^static void sde_crtc_destroy\(.*?^\}")
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    (path/"frame-types.inc").write_text("".join(parts), encoding="utf8")
    (path/"frame-code.inc").write_text("".join(code), encoding="utf8")
    exe = path/("frame.exe" if os.name == "nt" else "frame")
    subprocess.run([*shlex.split(os.getenv("HOSTCC","cc")), "-std=gnu11", "-O1",
                    "-Wall", "-Werror", "-UNDEBUG", "-I", tmp,
                    str(Path(__file__).with_name("frame-data.c")), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
