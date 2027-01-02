#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the two pre-power sections of the built-in N3 probe."""
from pathlib import Path
import os
import shlex
import subprocess
import sys
import tempfile

src = (Path(sys.argv[1]) / "drivers/input/touchscreen/houji_tcm.c").read_text(encoding="utf8")
probe = src.split("static int houji_tcm_probe(struct spi_device *spi)\n{", 1)[1]
first, allocation = probe.split("t = kzalloc(", 1)
second = allocation[allocation.index("t->avdd ="):allocation.index("ret = regulator_enable(")]
assert "spi->mode =" not in first + second
with tempfile.TemporaryDirectory() as directory:
    tmp = Path(directory)
    (tmp / "bus.inc").write_text(first + "t = &fixture;\n" + second, encoding="utf8")
    out = tmp / ("bus.exe" if os.name == "nt" else "bus")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-Wall", "-Wextra",
                    "-Werror", "-UNDEBUG", "-O2", "-I", str(tmp),
                    str(Path(__file__).with_name("touch-bus.c")), "-o", str(out)], check=True)
    subprocess.run([str(out)], check=True, timeout=10)
