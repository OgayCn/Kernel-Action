#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Independent archive and file-set checks. This test writes no bootable package."""
from pathlib import Path
import argparse
import runpy

f = runpy.run_path(str(Path(__file__).with_name("fragment.py")))


def reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("accepted invalid input")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ["kernel", "module-tree", "ramdisk", "starter", "volume"]:
        p.add_argument("--"+key, type=Path, required=True)
    a = p.parse_args()
    build = a.kernel.parent
    release = (build / "release.txt").read_text().strip()
    files = f["inputs"](build, a.module_tree, a.ramdisk, a.starter, a.volume)
    base = "lib/modules/" + release
    allowed = {"lib", "lib/modules", base, "houji", "houji/bin"}
    allowed.update("houji/" + n for n in (
        "bin/busybox", "start", "volume", "guard-storage.sh", "graphics-ready.sh",
        "sde-handoff.sh", "prepare.sh", "observe.sh", "touch-passive.sh", "report.sh",
        "stages.awk", "msm_drm.ko", "msm_kgsl.ko"))
    allowed.update(base + "/" + n for n in (
        "modules.load", "modules.dep", "modules.alias", "modules.softdep", "modules.blocklist",
        "zsmalloc.ko", "zram.ko"))
    assert set(files) == allowed
    assert files[base + "/modules.load"] == b"zsmalloc.ko\nzram.ko\n"
    blob = f["build_fragment"](files)
    assert blob == f["build_fragment"](files)
    reject(f["inspect"], blob[:-5], files)
    reject(f["inspect"], blob+b"TRAILING", files)
    reject(f["inspect"], blob.replace(b"houji/start\0", b"houji/other\0", 1), files)
    reject(f["inspect"], blob, dict(files, init=b"forbidden"))
    reject(f["inspect"], blob, {**files, "houji/start": b"not the executable"})
    reject(f["arm64_static"], files["houji/msm_kgsl.ko"])
    reject(f["arm64_static"], files["houji/msm_drm.ko"])
    print(f"PASS {len(files)} entries, {len(blob)} bytes, identity, static ARM64 and rejection cases")
