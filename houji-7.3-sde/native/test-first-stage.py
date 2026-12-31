#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Validate the release-specific directory and really load its modules on ARM64."""
from pathlib import Path
import argparse
import re
import runpy
import sys

here = Path(__file__).resolve().parent
common = runpy.run_path(str(here / "test-handoff.py"))
stage = runpy.run_path(str(here / "first-stage.py"))


def payload(binary, files):
    init = r"""#!/bin/busybox sh
export PATH=/bin
/bin/busybox --install -s /bin || poweroff -f
mount -t proc proc /proc && mount -t sysfs sys /sys && mount -t devtmpfs dev /dev || poweroff -f
exec </dev/console >/dev/console 2>&1
grep -q 'linux,dummy-virt' /sys/firmware/devicetree/base/compatible || poweroff -f
base=/lib/modules/$(uname -r)
[ -d "$base" ] && [ ! -e /lib/modules/modules.load ] || poweroff -f
while IFS= read -r name; do
    path=$base/$name
    row=$(grep -F "$path:" "$base/modules.dep") || poweroff -f
    set -- $row
    [ "$1" = "$path:" ] || poweroff -f
    shift
    for dep in "$@"; do
        f=$(basename "$dep" .ko)
        [ -d "/sys/module/$f" ] || poweroff -f
    done
    insmod "$path" || poweroff -f
    echo "FIRST-STAGE: $name"
done < "$base/modules.load"
[ -d /sys/module/zsmalloc ] && [ -d /sys/module/zram ] &&
    [ -b /dev/zram0 ] && [ "$(cat /sys/block/zram0/disksize)" = 0 ] || poweroff -f
for p in force_sysfs_fallback ignore_sysfs_fallback; do
    [ "$(cat /proc/sys/kernel/firmware_config/$p)" = 0 ] || poweroff -f
done
echo 'FIRST-STAGE: PASS'
poweroff -f
"""
    return common["archive"]({"bin": None, "bin/busybox": binary, "dev": None,
                              "dev/null": (1, 3), "dev/console": (5, 1), "proc": None, "sys": None,
                              "init": init, **files})


def verify(log):
    assert not re.search("Kernel panic|BUG:|Oops:|WARNING:|Unknown symbol|disagrees about version", log), log[-900:]
    assert re.findall("FIRST-STAGE: (.+)", log) == ["zsmalloc.ko", "zram.ko", "PASS"], log[-1000:]
    print("PASS first-stage indices, imports, two loads, zram0 and firmware interface")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--module-tree", type=Path, required=True, help="modules_install root")
    parser.add_argument("--kernel", type=Path, required=True)
    args, rest = parser.parse_known_args()
    build = args.kernel.parent
    release = (build / "release.txt").read_text().strip()
    files = stage["modules"](build, args.module_tree / "lib/modules" / release)
    config = (build / "kernel.config").read_text().splitlines()
    for opt in stage["REQUIRED"] + ["ZRAM", "ZSMALLOC"]:
        try:
            stage["check_config"]("\n".join(s for s in config if not s.startswith("CONFIG_" + opt + "=")))
        except ValueError:
            continue
        raise AssertionError(f"missing prerequisite accepted: {opt}")
    sys.argv = [sys.argv[0], "--kernel", str(args.kernel), *rest]
    common["run"](__doc__, payload, lambda _: files, verify, needs_dtb=False)
