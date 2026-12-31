#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the touch IRQ and debugfs counters concurrently on the build host."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

if len(sys.argv) != 2:
    sys.exit(f"usage: {Path(sys.argv[0]).name} <kernel>")
src = Path(sys.argv[1]) / "drivers/input/touchscreen/houji_tcm.c"
source = src.read_text(encoding="utf-8")


def extract(pattern):
    matches = list(re.finditer(pattern, source, re.M | re.S))
    if len(matches) != 1:
        raise ValueError(f"expected one {pattern} in {src}, found {len(matches)}")
    m = matches[0]
    return f'#line {source.count(chr(10), 0, m.start()) + 1} "{src.name}"\n{m[0]}\n'


counts = extract(r"^struct houji_tcm_counts \{.*?^\};")
functions = "".join(extract(rf"^static (?:int|void|irqreturn_t) houji_tcm_{fn}\([^;{{]*\)\s*\{{.*?^\}}")
                    for fn in ("report", "count_input", "irq", "counts_show"))
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "counts.inc").write_text(counts, encoding="utf-8")
    (Path(tmp) / "snapshots.inc").write_text(functions, encoding="utf-8")
    cc = shlex.split(os.environ.get("HOSTCC", "cc"))
    if os.name != "nt":
        cc.append("-pthread")
    exe = Path(tmp) / ("snapshots.exe" if os.name == "nt" else "snapshots")
    subprocess.run([*cc, "-std=gnu11", "-O2", "-Wall", "-Werror", "-UNDEBUG", "-I", tmp,
                    str(Path(__file__).with_name("touch-snapshots.c")), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=15)
