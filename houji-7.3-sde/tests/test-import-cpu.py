#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise CPU mapping users of imported display buffers with the real dma-buf wrappers."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

sde, kernel = map(Path, sys.argv[1:])
dma = kernel / "drivers/dma-buf/dma-buf.c"
source = sde / "msm/msm_gem.c"


def fragment(path, name):
    text = path.read_text(encoding="utf-8")
    matches = list(re.finditer(rf"^[\w][\w *]*\b{name}\([^;{{}}]*\)\s*\{{[\s\S]*?^\}}", text, re.M))
    if len(matches) != 1:
        raise ValueError(f"Missing or ambiguous {name} in {path}")
    return matches[0][0]


parts = [fragment(dma, fn) for fn in ("dma_buf_vmap_unlocked", "dma_buf_vunmap_unlocked")]
parts.append(fragment(sde / "msm/msm_gem.h", "is_vunmapable"))
parts.extend(fragment(source, fn) for fn in (
    "msm_import_get_cpu", "msm_import_put_cpu", "msm_gem_vunmap_locked", "get_vaddr",
    "msm_gem_get_vaddr", "msm_gem_put_vaddr",
))
destroy = fragment(source, "msm_gem_free_object")
if destroy.index("msm_import_put_cpu(") > destroy.index("drm_prime_gem_destroy("):
    raise ValueError("import mapping outlives the attachment")
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    (out / "import.inc").write_text("\n".join(parts), encoding="utf-8")
    exe = out / ("import.exe" if os.name == "nt" else "import")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1", "-Wall",
                    "-Werror", "-UNDEBUG", "-I", tmp, str(Path(__file__).with_name("import-cpu.c")),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
