#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""QEMU-only Android-style binderfs and DMA-BUF handoff between two processes."""
import argparse
from pathlib import Path
import runpy
import shutil

joint = runpy.run_path(str(Path(__file__).with_name("test-closure.py")))
common = joint["common"]
INIT = """#!/bin/busybox sh
export PATH=/bin
exec </dev/null >/dev/console 2>&1
trap 'echo CLOSURE_FAIL binder; /bin/busybox poweroff -f; while :; do /bin/busybox sleep 1; done' EXIT
/bin/busybox --install -s /bin || exit 1
set -eu
mount -t proc proc /proc
mount -t sysfs sys /sys
mount -t devtmpfs dev /dev
grep -q linux,dummy-virt /sys/firmware/devicetree/base/compatible
mount -t tmpfs tmpfs /dev
mkdir /dev/binderfs /dev/dma_heap
mount -t binder -o stats=global binder /dev/binderfs
for name in binder hwbinder vndbinder; do
    [ -c "/dev/binderfs/$name" ]
    ln -s "/dev/binderfs/$name" "/dev/$name"
done
for name in qcom,system qcom,system-uncached qcom,display; do
    IFS=: read -r major minor <"/sys/class/dma_heap/$name/dev"
    mknod "/dev/dma_heap/$name" c "$major" "$minor"
done
/fixture-binder
echo END_BINDER
trap - EXIT
poweroff -f
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("kernel", "ramdisk", "client"):
        p.add_argument("--"+key, type=Path, required=True)
    p.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    args = p.parse_args()
    if not args.qemu:
        p.error("QEMU missing")
    joint["fragment"]["validate"](args.kernel)
    files = {"init": INIT, "bin": None, "bin/busybox": common["busybox"](args.ramdisk),
             "fixture-binder": joint["fragment"]["arm64_static"](args.client.read_bytes()),
             "dev": None, "dev/null": (1, 3), "dev/console": (5, 1), "sys": None, "proc": None}
    for floor in (11, 5):
        test_floor(args, files, floor)


def test_floor(args, files, floor):
    files["init"] = INIT if floor == 11 else INIT.replace("/fixture-binder\n", "/fixture-binder --raise-floor\n")
    raw = common["archive"](files, executables=("init","bin/busybox","fixture-binder"))
    oneway = min(floor, 9)
    markers = []
    for dev, heap in (("binder", "system"), ("hwbinder", "system-uncached"), ("vndbinder", "display")):
        markers.append(f"BINDER NICE /dev/{dev} sync=3 reply=9 oneway={oneway} free={oneway} idle=9 floor={floor} restored=9")
        markers.append(f"BINDER CLAMP /dev/{dev} receiver=128:768 sender=512:896,640:960,64:512")
        markers.append(f"BINDER PASS /dev/{dev} /dev/dma_heap/qcom,{heap}")
    markers.append("END_BINDER")
    for cpu in ("max", "cortex-a76"):
        joint["run"](args, f"{cpu} binderfs FD transfer, sync, oneway, free, idle, node nice {floor} and task clamps",
                     raw, markers, entry="/init", observed_prefix="BINDER ", display_pool=True, cpu=cpu)


if __name__ == "__main__":
    main()
