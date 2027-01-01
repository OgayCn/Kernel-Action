#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Android 17 release-directory module loading in independent ARM64 guests.

Only the freshly compiled open kernel modules are passed to the guest.
The model does not start Android, emulate vendor services or run phone files.
"""
import argparse
from pathlib import Path
import runpy
import shutil

here = Path(__file__).resolve().parent
joint = runpy.run_path(str(here / "test-closure.py"))
common = joint["common"]
stage = joint["fragment"]["stage"]

# We assert the library result, number of inserts and real sysfs devices
# independently. A true library return can mean an empty or filtered list.
INIT = r"""#!/houji/bin/busybox sh
export PATH=/houji/bin
exec </dev/null >/dev/console 2>&1
/houji/bin/busybox --install -s /houji/bin || exit 1
set -eu
mount -t proc proc /proc
mount -t sysfs sys /sys
grep -q linux,dummy-virt /sys/firmware/devicetree/base/compatible
[ ! -d /sys/module/zram ] && [ ! -d /sys/module/zsmalloc ] || exit 1
rc=0
/fixture-listed || rc=$?
echo "GUEST_RC=$rc"
for path in /sys/module/zsmalloc /sys/module/zram /sys/block/zram0; do
    if [ -e "$path" ]; then echo "SEEN=$path"; fi
done
echo END_LISTED
poweroff -f
"""

CASES = {
    "release directory": (1, 2),
    "transitive": (1, 2),
    "reverse order": (1, 2),
    "repeated": (1, 2),
    "first absent": (0, 0),
    "second absent": (0, 1),
    "missing index": (0, 0),
    "empty list": (1, 0),
    "filtered second": (1, 1),
    "wrong release path": (0, 0),
}


def fixture(files, base, case):
    result = dict(files)
    load, index = base + "/modules.load", base + "/modules.dep"
    if case == "transitive":
        result[load] = b"zram.ko\n"
    elif case == "reverse order":
        result[load] = b"zram.ko\nzsmalloc.ko\n"
    elif case == "repeated":
        result[load] *= 2
    elif case == "first absent":
        del result[base + "/zsmalloc.ko"]
    elif case == "second absent":
        del result[base + "/zram.ko"]
    elif case == "missing index":
        del result[index]
    elif case == "empty list":
        result[load] = b""
    elif case == "filtered second":
        result[base + "/modules.blocklist"] = b"blocklist zram\n"
    elif case == "wrong release path":
        result[index] = result[index].replace(base.encode(), b"lib/modules/other")
    elif case != "release directory":
        raise ValueError(case)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("kernel", "ramdisk", "module-tree", "client", "dtb", "starter", "volume", "test-volume"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    args = parser.parse_args()
    if not args.qemu:
        parser.error("QEMU missing")
    root = args.kernel.parent
    release = (root/"release.txt").read_text().strip()
    files = stage["modules"](root, args.module_tree/"lib/modules"/release)
    args.client = joint["fragment"]["arm64_static"](args.client.read_bytes())
    joint["fragment"]["validate"](args.kernel)
    full = joint["fragment"]["inputs"](root, args.module_tree, args.ramdisk, args.starter, args.volume)
    assert "fixture-listed" not in full
    joint["run"](args, "AOSP17 after UFS handoff", joint["joint"](args, full, "normal"),
                 ["HOUJI-NATIVE: protected", "HOUJI-NATIVE: display-registered", "HOUJI-NATIVE: gpu-registered",
                  "HOUJI-NATIVE: handoff", "FRESH_DEV_MASKS_OK", "AOSP17 listed=1 inserted=2",
                  "FRESH_DEV_MODULES_OK", "STUB_INIT_OK"], disk="normal")
    files.update({"init": INIT, "houji": None, "houji/bin": None, "fixture-listed": args.client,
                  "houji/bin/busybox": common["busybox"](args.ramdisk),
                  "dev": None, "dev/null": (1, 3), "dev/console": (5, 1), "sys": None, "proc": None})
    for name, (result, count) in CASES.items():
        raw = common["archive"](fixture(files, "lib/modules/" + release, name),
                                executables=("init","houji/bin/busybox","fixture-listed"))
        markers = [f"AOSP17 listed={result} inserted={count}", f"GUEST_RC={0 if count==2 and result else 1}"]
        nodes = ["SEEN=/sys/module/zsmalloc","SEEN=/sys/module/zram","SEEN=/sys/block/zram0"]
        markers += nodes[:3 if count == 2 else count] + ["END_LISTED"]
        directory = "/lib/modules/" + release
        missing = {"first absent": directory+"/zsmalloc.ko", "second absent": directory+"/zram.ko",
                   "wrong release path": "/lib/modules/other/zsmalloc.ko"}.get(name)
        joint["run"](args, name, raw, markers, entry="/init", observed_prefix="SEEN=", missing=missing)


if __name__ == "__main__":
    main()
