#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the pinned host DCVS resource paths with a deterministic work model."""
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import sys
import tempfile

root = Path(__file__).resolve().parent
source = Path(sys.argv[1])
code = (source/"kgsl_pwrscale.c").read_text(encoding="utf8")
adreno = (source/"adreno.c").read_text(encoding="utf8")


def function(name):
    part, = re.findall(rf"^(?:static )?void {name}\([^;{{]*?\)\n\{{.*?^\}}", code, re.M | re.S)
    return part + "\n"


callbacks = "".join(map(function, ("do_devfreq_suspend", "do_devfreq_resume", "do_devfreq_notify")))
init = function("kgsl_pwrscale_tz_init")
# The storage, frequency table and bus policy precede the first allocation.
start = init.index("\tpwrscale->enabled = false;")
end = init.index("\t/* Set default bus control")
init = init[:init.index("\tint i, ret;")] + "\tint ret;\n" + init[start:end] + \
    init[init.index("\tpwrscale->devfreq_wq = create_freezable_workqueue"):]
init = init.replace("struct kgsl_pwrctrl *pwr = &device->pwrctrl;", "")
init = init.replace("struct msm_adreno_extended_profile *gpu_profile;",
                    "struct msm_adreno_extended_profile *gpu_profile = &device->pwrscale.gpu_profile;")
detach, = re.findall(r"(\tkgsl_mutex_lock\(&device->mutex\);\n"
                     r"\tdevice->pwrscale.devfreq_ready = false;\n"
                     r"\tdevice->pwrscale.enabled = false;\n"
                     r"\tkgsl_mutex_unlock\(&device->mutex\);)\n\tkgsl_pwrscale_close\(device\);", adreno)
assert "if (device->pwrscale.devfreq_ready)" in function("kgsl_pwrscale_tz_disable")
assert "if (device->pwrscale.devfreq_ready)" in function("kgsl_pwrscale_tz_enable")
with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    (folder/"callbacks.inc").write_text(callbacks)
    (folder/"resource.inc").write_text(init + function("kgsl_pwrscale_tz_close") +
        "static void quiesce(struct kgsl_device *device) {\n" + detach + "\n}\n")
    exe = folder/("replay.exe" if os.name == "nt" else "replay")
    sp.run([*shlex.split(os.environ.get("HOSTCC", "cc")), "-std=gnu11", "-O2", "-UNDEBUG",
            "-Wall", "-Wextra", "-Werror", "-I", str(folder), root/"pwrscale.c", "-o", exe],
           check=True, timeout=180)
    sp.run([exe], check=True, timeout=15)
