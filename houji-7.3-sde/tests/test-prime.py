#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay ordinary SDE PRIME imports with the kernel's real dma-buf locking wrappers."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

sde, kernel = map(Path, sys.argv[1:])
source = sde / "msm/msm_gem_prime.c"
dma = kernel / "drivers/dma-buf/dma-buf.c"
prime = kernel / "drivers/gpu/drm/drm_prime.c"


def fragment(path, pattern):
    code = path.read_text(encoding="utf-8")
    matches = list(re.finditer(pattern, code, re.M | re.S))
    if len(matches) != 1:
        raise ValueError(f"{path}: expected one match for {pattern}, got {len(matches)}")
    match = matches[0]
    return f'#line {code.count(chr(10), 0, match.start()) + 1} "{path.name}"\n{match[0]}\n'


# Exercise the normal, immediately mapped import using the mock display device.
# Keep ownership, mapping, object creation and every unwind label verbatim.
ordinary = [
    fragment(source, r"^\tget_dma_buf\(dma_buf\);\s*if \(!kms \|\| .*?^\t\}"),
    fragment(source, r"^\tattach = dma_buf_attach\(dma_buf, attach_dev\);.*?^\t\}"),
    fragment(source, r"^\t\tsgt = dma_buf_map_attachment(?:_unlocked)?\(attach,.*?^\t\t\}"),
    fragment(source, r"^\tobj = dev->driver->gem_prime_import_sg_table\(.*?^\}"),
]
core = [
    fragment(dma, r"^struct sg_table \*\s*dma_buf_map_attachment_unlocked\(.*?^\}"),
    fragment(dma, r"^void dma_buf_unmap_attachment_unlocked\(.*?^\}"),
    fragment(prime, r"^void drm_prime_gem_destroy\(.*?^\}"),
]
caller = fragment(prime, r"^int drm_gem_prime_fd_to_handle\(.*?^\}")

with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    for name, code in (("core", "".join(core)), ("import", "".join(ordinary)), ("caller", caller)):
        (out / f"{name}.inc").write_text(code, encoding="utf-8")
    exe = out / ("prime.exe" if os.name == "nt" else "prime")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1",
                    "-Wall", "-Werror", "-UNDEBUG", "-I", tmp,
                    str(Path(__file__).with_name("prime.c")), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
