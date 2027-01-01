#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Fault-inject the actual probe/remove control flow. No device or DSP I/O."""
from pathlib import Path
import os
import shlex
import subprocess as sp
import sys
import tempfile

root = Path(sys.argv[1]) / "techpacks-conn/src/audio-kernel/asoc/codecs/cs35l41"
driver = (root / "cs35l41.c").read_text()
bus = (root / "cs35l41-i2c.c").read_text()
assert "PROBE_FAILED_REGISTER_DUMMY_DAI" not in driver and "dummy_codec" not in driver
assert "cs35l41_id_i2c" not in bus and 'compatible = "cirrus,cs35l41"' not in bus
assert "return cs35l41_probe(cs35l41, NULL);" in bus
gate = bus[bus.index("static int houji_amp_check"):bus.index("#include <linux/version.h>", bus.index("static int houji_amp_check"))]
probe = driver[driver.index("int cs35l41_probe("):driver.index("int mievent_report(", driver.index("int cs35l41_probe("))]
model = Path(__file__).with_name("test-amp.c").read_text()
assert model.count("/* DRIVER */") == 1
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / "model.c"
    src.write_text(model.replace("/* DRIVER */", gate + probe))
    exe = src.with_suffix(".exe" if os.name == "nt" else "")
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) + [
        "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
