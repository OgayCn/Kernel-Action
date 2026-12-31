#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the SDE callbacks between the kernel's GEM and dma-buf vmap APIs."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

sde, kernel = map(Path, sys.argv[1:])
dma = kernel / "drivers/dma-buf/dma-buf.c"
gem = kernel / "drivers/gpu/drm/drm_gem.c"
prime = sde / "msm/msm_gem_prime.c"


def fragment(path, pattern):
    code = path.read_text(encoding="utf-8")
    matches = list(re.finditer(pattern, code, re.M | re.S))
    if len(matches) != 1:
        raise ValueError(f"{path}: expected one match for {pattern}, got {len(matches)}")
    m = matches[0]
    return f'#line {code.count(chr(10), 0, m.start()) + 1} "{path.name}"\n{m[0]}\n'


parts = [
    fragment(dma, r"^int dma_buf_vmap\(.*?^\}"),
    fragment(dma, r"^void dma_buf_vunmap\(.*?^\}"),
    fragment(gem, r"^int drm_gem_vmap_locked\(.*?^\}"),
    fragment(gem, r"^void drm_gem_vunmap_locked\(.*?^\}"),
    fragment(gem, r"^int drm_gem_vmap\(.*?^\}"),
    fragment(gem, r"^void drm_gem_vunmap\(.*?^\}"),
    fragment(prime, r"^#if \(LINUX_VERSION_CODE >= KERNEL_VERSION\(5, 19, 0\)\)\n"
                    r"(?:(?!^#endif).)*?^int msm_gem_prime_vmap\(.*?^void msm_gem_prime_vunmap\(.*?^\}"),
]
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    (out / "vmap.inc").write_text("".join(parts), encoding="utf-8")
    exe = out / ("vmap.exe" if os.name == "nt" else "vmap")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1",
                    "-Wall", "-Werror", "-UNDEBUG", "-I", tmp,
                    str(Path(__file__).with_name("prime-vmap.c")), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
