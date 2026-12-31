#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the private KMS pass without DRM, device access or real signals."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
diag = Path(sys.argv[1]) if len(sys.argv) > 1 else here.parent / "diag"
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / ("private-round.exe" if os.name == "nt" else "private-round")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-Wall",
                    "-Werror", "-O2", "-UNDEBUG", "-I", str(diag),
                    str(here / "private-round.c"), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
