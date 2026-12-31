#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay touch IRQ and work teardown without a controller or input data."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

path = Path(sys.argv[1]) / "drivers/input/touchscreen/houji_tcm.c"
source = path.read_text(encoding="utf-8")
code = []
for name in ("houji_stream_unregister", "houji_tcm_debug_remove",
             "houji_tcm_schedule_recovery", "houji_tcm_recover",
             "houji_tcm_cancel_recovery", "houji_tcm_setup_input",
             "houji_tcm_suspend", "houji_tcm_resume"):
    pattern = rf"^static (?:void|int) {name}\([^;{{]*\)\s*\{{.*?^\}}"
    match = re.search(pattern, source, re.M | re.S)
    if not match:
        raise ValueError(f"Missing definition of {name} in {path}")
    code.append(match[0])

with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "lifetime.inc").write_text("\n".join(code) + "\n", encoding="utf-8")
    exe = Path(tmp) / ("lifetime.exe" if os.name == "nt" else "lifetime")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1",
                    "-Wall", "-Werror", "-I", tmp, str(Path(__file__).with_name("touch-lifetime.c")),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
