#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay worker setup and display teardown with a fake IRQ and kthreads."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

msm = Path(sys.argv[1]) / "msm"
main = msm / "msm_drv.c"
sde = msm / "sde/sde_irq.c"
core = msm / "sde/sde_core_irq.c"


def fragment(path, name):
    # First definition selects the >= 5.15 implementation.
    source = path.read_text(encoding="utf-8")
    match = re.search(rf"^(?:static )?(?:int|void) {name}\([\s\S]*?^\}}", source, re.M)
    if not match:
        raise ValueError(f"Missing definition of {name}")
    body = match[0]
    if name == "msm_drm_uninit":
        # Omit unrelated VRAM and component teardown.
        end = body.index("\n\tif (priv->vram.paddr)")
        body = body[:end] + "\n\treturn 0;\n}"
    return body


def run(name, items):
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / (name + (".exe" if os.name == "nt" else ""))
        code = "\n".join(fragment(path, fn) for path, fn in items)
        (Path(tmp) / f"{name}.inc").write_text(code, encoding="utf-8")
        subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1",
                        "-Wall", "-Werror", "-UNDEBUG", "-Wno-unused-variable", "-I", tmp,
                        str(Path(__file__).with_name(name + ".c")), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


run("workers", [(main, fn) for fn in (
    "msm_drm_display_thread_create", "msm_irq_uninstall",
    "msm_atomic_flush_display_threads", "msm_drm_uninit")])
run("irq", [(core, "sde_core_irq_preinstall"), (sde, "sde_irq_update"),
            (sde, "sde_irq_preinstall"), (main, "msm_irq_preinstall"),
            (main, "msm_irq_postinstall"), (main, "msm_irq_install"),
            (main, "msm_irq_uninstall")])
