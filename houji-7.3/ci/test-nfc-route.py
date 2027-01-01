#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the vendor GPIO acquisition and unwind functions on a host."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

path = Path(sys.argv[1]) / "nfc"
source = (path / "common.c").read_text()
probe = (path / "i2c_drv.c").read_text().split("/* interrupt initializations */", 1)[1]
if (probe.count("ret = nfc_post_init(nfc_dev);") != 3 or
        probe.count("goto err_post_init;") != 2 or
        not probe.index("if(!nfc_hw_secure_check())") < probe.index("ret = nfc_post_init(")
        < probe.index("goto err_post_init;") < probe.index("smp_store_release(")):
    raise ValueError("check probe failure propagation and secure state gating")
code = []
for name in ("configure_gpio", "nfc_clkreq_irq", "nfc_release_post",
             "gpio_free_all", "nfc_post_init"):
    pattern = rf"^(?:static )?(?:int|void|irqreturn_t) {name}\([^;{{]*\)\s*\{{.*?^\}}"
    fn, = re.findall(pattern, source, re.M | re.S)
    code.append(fn)

with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "route.inc").write_text("\n".join(code) + "\n")
    exe = Path(tmp) / ("route.exe" if os.name == "nt" else "route")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1",
                    "-Wall", "-Werror", "-I", tmp, str(Path(__file__).with_name("nfc-route.c")),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
