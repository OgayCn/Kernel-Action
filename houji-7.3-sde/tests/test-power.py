#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the patched display power callbacks on a host with simulated hardware."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

msm = Path(sys.argv[1]) / "msm"
sde = msm / "sde"


def fragment(path, name):
    source = path.read_text(encoding="utf-8")
    # Exclude forward declarations, notably sde_kms_handle_power_event().
    pattern = rf"^(?:static )?(?:void |int |struct sde_power_event \*){name}\([^;{{]*\)\s*\{{.*?^\}}"
    match = re.search(pattern, source, re.M | re.S)
    if not match:
        raise ValueError(f"Missing definition of {name} in {path}")
    return match[0]


header = (msm / "sde_power_handle.h").read_text(encoding="utf-8")
code = re.findall(r"^#define SDE_POWER_EVENT_.*", header, re.M)
for path, fn in (
    (msm / "sde_power_handle.c", "sde_power_handle_register_event"),
    (msm / "sde_power_handle.c", "sde_power_event_trigger_locked"),
    (sde / "sde_irq.c", "sde_irq_update"),
    (sde / "sde_hw_uidle.c", "sde_hw_uidle_houji_power"),
    (sde / "sde_kms.c", "sde_kms_handle_power_event"),
    (sde / "sde_kms.c", "sde_kms_postinit"),
):
    code.append(fragment(path, fn))

with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "power.inc").write_text("\n".join(code) + "\n", encoding="utf-8")
    exe = Path(tmp) / ("power.exe" if os.name == "nt" else "power")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1",
                    "-Wall", "-Werror", "-I", tmp, str(Path(__file__).with_name("power.c")),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
