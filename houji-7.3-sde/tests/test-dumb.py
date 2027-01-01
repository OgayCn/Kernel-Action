#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay local WC dumb buffers, CPU faults and DMA lifetime on the host."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

msm = Path(sys.argv[1]) / "msm"
gem = (msm / "msm_gem.c").read_text(encoding="utf-8")


def extract(text, name):
    signature = rf"^\w[\w *]*\b{name}\([^;{{}}]*\)\s*"
    if name == "msm_gem_fault":  # MiCode switches linkage at Linux 5.15.
        signature = rf"^#if [^\n]+\n{signature}#else\n{signature}#endif\n"
    matches = re.findall(signature + r"\{[\s\S]*?^\}", text, re.M)
    if len(matches) != 1:
        raise ValueError(f"Missing or ambiguous {name}")
    return matches[0]


parts = [extract((msm / "msm_drv.h").read_text(encoding="utf-8"), "align_pitch")]
parts.extend(extract(gem, fn) for fn in (
    "use_pages", "msm_local_dma_map", "get_pages", "put_pages", "msm_gem_get_pages",
    "msm_gem_dumb_create", "msm_gem_mmap_obj", "msm_gem_fault",
))
prime = (msm / "msm_gem_prime.c").read_text(encoding="utf-8")
parts.extend(extract(prime, fn) for fn in ("msm_gem_prime_pin", "msm_gem_prime_get_sg_table"))
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    (out / "dumb.inc").write_text("\n".join(parts), encoding="utf-8")
    exe = out / ("dumb.exe" if os.name == "nt" else "dumb")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1", "-Wall",
                    "-Werror", "-UNDEBUG", "-I", tmp, str(Path(__file__).with_name("dumb.c")),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
