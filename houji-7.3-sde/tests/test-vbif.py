#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the patched Houji AXI halt handshake against a host MMIO model."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]) / "msm/sde/sde_hw_vbif.c"
code = source.read_text(encoding="utf-8")


def extract(pattern):
    matches = list(re.finditer(pattern, code, re.M))
    if len(matches) != 1:
        raise ValueError(f"{source}: expected one match for {pattern}")
    match = matches[0]
    return f'#line {code.count(chr(10), 0, match.start()) + 1} "{source.name}"\n{match[0]}\n'


with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    registers = ("VBIF_CLKON", "VBIF_AXI_HALT_CTRL0", "VBIF_AXI_HALT_CTRL1")
    regs = "".join(extract(rf"^#define\s+{name}\s+.*$") for name in registers)
    body = extract(r"^int sde_hw_vbif_houji_power\([^;{}]*\)\s*\{[\s\S]*?^\}")
    (out / "vbif-regs.inc").write_text(regs, encoding="utf-8")
    (out / "vbif.inc").write_text(body, encoding="utf-8")
    exe = out / ("vbif.exe" if os.name == "nt" else "vbif")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1",
                    "-Wall", "-Werror", "-UNDEBUG", "-I", tmp,
                    str(Path(__file__).with_name("vbif.c")), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
