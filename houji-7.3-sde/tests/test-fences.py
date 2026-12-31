#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check SDE plane dependency collection, references and CPU reservation usage."""
from pathlib import Path
import os
import re
import shlex
import subprocess
import sys
import tempfile

msm = Path(sys.argv[1]) / "msm"
resv = Path(sys.argv[2]) / "include/linux/dma-resv.h"
atomic = msm / "msm_atomic.c"


def definition(path, pattern):
    source = path.read_text(encoding="utf-8")
    item, = re.findall(pattern, source, re.M)
    return item + "\n"


commit = definition(atomic, r"^int msm_atomic_commit\([^;{}]*\)\s*\{[\s\S]*?^\}")
order = ["drm_atomic_helper_prepare_planes(dev, state)",
         "for_each_new_plane_in_state(state, plane, new_plane_state, i)",
         "ret = msm_atomic_collect_fences(new_plane_state);", "goto err_free;",
         "ret = msm_commit_get_power(c);", "drm_atomic_helper_swap_state(state, false)",
         "err_free:", "msm_commit_put_power(c);", "error:", "drm_atomic_helper_unprepare_planes(dev, state);"]
pos = 0
for text in order:
    pos = commit.index(text, pos) + len(text)
assert "drm_atomic_helper_cleanup_planes(" not in re.sub(r"/\*[\s\S]*?\*/", "", commit)
complete = definition(atomic, r"^static void complete_commit\([^;{}]*\)\s*\{[\s\S]*?^\}")
assert complete.index("drm_atomic_helper_wait_for_fences") < complete.index("kms->funcs->prepare_commit")
assert "drm_atomic_helper_cleanup_planes(dev, state);" in complete

with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    enum = definition(resv, r"^enum dma_resv_usage \{[\s\S]*?^\};")
    usage = definition(resv, r"^static inline enum dma_resv_usage dma_resv_usage_rw\([^;{}]*\)\s*\{[\s\S]*?^\}")
    (out / "resv.inc").write_text(enum + usage, encoding="utf-8")
    collect = definition(atomic, r"^static int msm_atomic_collect_fences\([^;{}]*\)\s*\{[\s\S]*?^\}")
    prep = definition(msm / "msm_gem.c", r"^int msm_gem_cpu_prep\([^;{}]*\)\s*\{[\s\S]*?^\}")
    (out / "fences.inc").write_text(collect + prep, encoding="utf-8")
    binary = out / ("fences.exe" if os.name == "nt" else "fences")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-Wall", "-Werror",
                    "-O1", "-UNDEBUG", "-I", tmp, str(Path(__file__).with_name("fences.c")),
                    "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=10)
