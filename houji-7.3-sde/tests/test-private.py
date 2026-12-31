#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the additional private-fence pass with fake ioctls and Linux UAPI headers."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

tests = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / ("private.exe" if os.name == "nt" else "private")
    subprocess.run([*shlex.split(os.environ.get("HOSTCC", "cc")), "-std=gnu11",
                    "-O2", "-Wall", "-Werror", str(tests / "private.c"), "-o", str(exe)],
                   check=True)
    subprocess.run([str(exe)], check=True, timeout=30)
