#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay private SDE fence waits from the patched tree against timed producers."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

src = Path(sys.argv[1]) / "msm/sde"
kernel = Path(sys.argv[2])


def extract(path, name):
    fn, = re.findall(r"^(?:static |inline |signed |int |long )+" + name +
                     r"\([^;{}]*\)\s*\{[\s\S]*?^\}", path.read_text(encoding="utf8"), re.M)
    return fn + "\n"


body = (extract(kernel / "include/linux/dma-fence.h", "dma_fence_get_status_locked") +
        extract(kernel / "drivers/dma-buf/dma-fence.c", "dma_fence_get_status") +
        extract(src / "sde_fence.c", "sde_sync_wait") +
        extract(src / "sde_plane.c", "sde_plane_wait_input_fence") +
        extract(src / "sde_crtc.c", "_sde_crtc_fences_wait_list"))
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    (out / "input-status.inc").write_text(body, encoding="utf8")
    binary = out / ("input.exe" if os.name == "nt" else "input")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-Wall", "-Werror",
                    "-O1", "-UNDEBUG", "-I", tmp, str(Path(__file__).with_name("input-status.c")),
                    "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=15)
