#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise SDE's mapped table, plane rollback and deferred prepare paths."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

sde, kernel = map(Path, sys.argv[1:])
msm = sde / "msm"
drm = kernel / "drivers/gpu/drm"
plane = msm / "sde/sde_plane.c"


def extract(path, pattern):
    source = path.read_text(encoding="utf-8")
    matches = list(re.finditer(pattern, source, re.M | re.S))
    if len(matches) != 1:
        raise ValueError(f"{path}: expected one {pattern}, got {len(matches)}")
    m = matches[0]
    return f'#line {source.count(chr(10), 0, m.start()) + 1} "{path.name}"\n{m[0]}\n'


def functions(path, names):
    return "".join(extract(path, rf"^[\w][\w *\n]*\b{name}\([^;{{}}]*\)\s*\{{.*?^\}}")
                   for name in names.split())


vma = functions(drm / "drm_prime.c", "drm_prime_get_contiguous_size")
vma += functions(msm / "msm_smmu.c", "msm_smmu_map_dma_buf msm_smmu_unmap_dma_buf msm_smmu_destroy")
vma += functions(msm / "msm_gem_vma.c", """
    smmu_aspace_destroy iommu_aspace_destroy msm_gem_address_space_destroy
    msm_gem_address_space_put smmu_aspace_map_vma smmu_aspace_unmap_vma
""")
fb = functions(msm / "msm_fb.c", "msm_framebuffer_prepare msm_framebuffer_cleanup")
fb += functions(plane, "_sde_plane_get_aspace sde_plane_prepare_fb sde_plane_cleanup_fb")
fb += functions(drm / "drm_atomic_helper.c", "drm_atomic_helper_prepare_planes drm_atomic_helper_unprepare_planes")
# Replay the late prepare in _sde_plane_set_scanout, stopping before hardware I/O.
late = extract(plane, r"^\tif \(aspace && pstate->defer_prepare_fb\) \{.*?^\t\}")
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    for name, code in (("vma", vma), ("fb", fb), ("late", late)):
        (out / f"{name}.inc").write_text(code, encoding="utf-8")
    exe = out / ("scanout.exe" if os.name == "nt" else "scanout")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1",
                    "-Wall", "-Werror", "-UNDEBUG", "-I", tmp,
                    str(Path(__file__).with_name("scanout.c")), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
