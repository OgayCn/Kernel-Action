#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inject failures at KGSL component, thermal and PM QoS acquisition sites."""
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import sys
import tempfile

here = Path(__file__).resolve().parent
code = (Path(sys.argv[1])/"kgsl_pwrctrl.c").read_text()


def take(name):
    f, = re.findall(rf"^(?:static )?(?:void|int) {name}\([^;{{]*?\)\n\{{.*?^\}}", code, re.M | re.S)
    return f + "\n"


init = take("kgsl_pwrctrl_init")
init = init[:init.index("\tresult = _get_clocks")] + init[init.index("\tresult = kgsl_register_gdsc_notifier"):]
init = init.replace("int i, result, freq;", "int result;")
src = "".join(map(take, ("kgsl_release_gdscs", "kgsl_pwrctrl_probe_gdscs",
                         "register_thermal_cooling_device"))) + init + take("kgsl_pwrctrl_close")
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    (tmp/"thermal.inc").write_text(src)
    exe = tmp/("test.exe" if os.name == "nt" else "test")
    sp.run([*shlex.split(os.environ.get("HOSTCC", "cc")), "-std=gnu11", "-O2", "-UNDEBUG",
            "-Wall", "-Wextra", "-Werror", "-I", str(tmp), here/"thermal.c", "-o", exe],
           check=True, timeout=120)
    sp.run([exe], check=True, timeout=15)
