#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the Android storage preflight with real UFS and GPT on a disposable disk."""
import argparse
import binascii
import hashlib
import os
from pathlib import Path
import re
import runpy
import shutil
import struct
import subprocess
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
common = runpy.run_path(str(HERE / "test-handoff.py"))
SECTOR = 4096
N = 16384


def disk(path, mode):
    # QEMU UFS reports logical sectors of 4096. Both protected ranges contain
    # nonzero bytes on disk, including at all six points checked by the guest.
    length = N * SECTOR
    gpt = bytearray(128 * 128)
    ident = uuid.UUID("0fc63daf-8483-4772-8e79-3d69d8477de4").bytes_le
    parts = [("metadata", 256, 4351), ("userdata", 4608, 12799)]
    if mode == "duplicate":
        parts.append(("userdata", 13056, 15359))
    if mode == "missing":
        parts.pop()
    if mode == "overlap":
        parts[1] = ("userdata", 4096, 12799)
    if mode == "short":
        parts[0] = ("metadata", 256, 2047)
    for i, (name, start, end) in enumerate(parts):
        struct.pack_into("<16s16sQQQ72s", gpt, 128*i, ident, uuid.UUID(int=i+1).bytes_le,
                         start, end, 0, name.encode("utf-16le"))

    def header(at, other, table):
        raw = bytearray(struct.pack("<8sIIIIQQQQ16sQIII", b"EFI PART", 0x10000, 92, 0, 0, at, other,
                                    6, N-6, uuid.UUID(int=10).bytes_le, table, 128, 128, binascii.crc32(gpt)))
        struct.pack_into("<I", raw, 16, binascii.crc32(raw))
        return raw

    mbr = bytearray(SECTOR)
    mbr[450] = 0xee
    struct.pack_into("<II", mbr, 454, 1, N-1)
    mbr[510:512] = b"\x55\xaa"
    with path.open("wb") as f:
        f.write(mbr)
        f.write(header(1, N-1, 2))
        f.seek(2*SECTOR)
        f.write(gpt)
        # Include the two outside guard blocks at LBA 255 and 12800.
        f.seek(255*SECTOR)
        for _ in range(50):
            f.write(b"\xa7" * (1 << 20))
        f.seek((N-5)*SECTOR)
        f.write(gpt)
        f.write(header(N-1, 1, N-5))
        f.truncate(length)


def guard(mode):
    script = (HERE / "guard-storage.sh").read_text(encoding="utf-8")
    # This guest has a PCI UFS host. Keep the phone-only guard in one test.
    if mode != "foreign":
        host = "/sys/devices/platform/soc/1d84000.ufshc/host*"
        assert script.count(host) == script.count("/sys/bus/platform") == 1
        script = script.replace(host, "*/pci*/host*")
        if mode != "wrong_bus":
            script = script.replace("/sys/bus/platform", "/sys/bus/pci")
    if mode == "short_read":
        assert script.count("count=256") == 1
        script = script.replace("count=256", "count=255")
    if mode == "nonzero":
        assert script.count('if="$node"') == 1
        script = script.replace('if="$node"', 'if=/original')
    return script


def guest(binary, mode):
    script = guard(mode)
    init = r"""#!/bin/busybox sh
export PATH=/bin LC_ALL=C
/bin/busybox --install -s /bin || poweroff -f
mount -t proc proc /proc && mount -t sysfs sys /sys &&
    mount -t devtmpfs dev /dev || poweroff -f
exec </dev/console >/dev/console 2>&1
grep -q 'linux,dummy-virt' /sys/firmware/devicetree/base/compatible || poweroff -f
i=0
until [ -b /dev/sda1 ]; do
    [ "$i" -lt 10 ] || poweroff -f
    sleep 1; i=$((i+1))
done
grep -q QEMU /sys/block/sda/device/vendor || poweroff -f
p=/sys/module/ufshcd_core/parameters
if [ MODE = previous ]; then echo 0:256:1 > "$p/houji_blank" || poweroff -f; fi
sh /guard
echo RESULT $?
if [ MODE = normal ]; then
    cat "$p/houji_blank"
    sh /guard
    echo REPEAT $?
    # Verify both endpoints and the two immediately adjacent nonblank blocks.
    for i in 255 4352 4607 12800; do
        dd if=/dev/sda of=/dev/testblock bs=4096 skip=$i count=1 2>/dev/null &&
            cmp -s /dev/testblock /original || poweroff -f
    done
    for i in 256 4351 4608 12799; do
        dd if=/dev/sda of=/dev/testblock bs=4096 skip=$i count=1 2>/dev/null &&
            cmp -s /dev/testblock /zero || poweroff -f
    done
    echo EXTENTS_OK
elif [ MODE = short_read ] || [ MODE = nonzero ]; then
    [ "$(wc -l < "$p/houji_blank")" -eq 2 ] || poweroff -f
    [ ! -e /dev/.houji-storage/sample ] || poweroff -f
else
    [ MODE = previous ] || [ -z "$(cat "$p/houji_blank")" ] || poweroff -f
fi
echo STOPPED
poweroff -f
"""
    return common["archive"]({"dev": None, "proc": None, "sys": None, "dev/console": (5, 1),
                              "dev/null": (1, 3), "bin": None, "bin/busybox": binary, "guard": script,
                              "original": b"\xa7" * SECTOR, "zero": bytes(SECTOR),
                              "init": init.replace("MODE", mode)})


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").digest()


def run(args, mode, expected):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        image = root / "disk"
        disk(image, mode)
        before = digest(image)
        (root / "initrd").write_bytes(guest(common["busybox"](args.ramdisk), mode))
        env = dict(os.environ, HOME=temp, USERPROFILE=temp, TMP=temp, TEMP=temp, APPDATA=temp, LOCALAPPDATA=temp)
        opts = "console=ttyAMA0 rdinit=/init panic=-1 loglevel=3"
        if mode != "disabled":
            opts += " ufshcd_core.houji_overlay=1"
        cmd = [args.qemu.resolve(), "-no-user-config", "-nodefaults", "-display", "none", "-monitor", "none",
               "-nic", "none", "-serial", "stdio", "-no-reboot", "-accel", "tcg", "-machine", "virt,gic-version=3",
               "-cpu", "max", "-smp", "2", "-m", "2G", "-device", "ufs,id=ufs0,serial=citest",
               "-drive", "file=disk,format=raw,if=none,id=d0", "-device", "ufs-lu,drive=d0,bus=ufs0,lun=0",
               "-kernel", args.kernel.resolve(), "-initrd", "initrd", "-append", opts]
        proc = subprocess.run(cmd, cwd=temp, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=100, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        assert digest(image) == before, f"{mode}: backing file changed"
        log = proc.stdout.decode(errors="replace").replace("\r", "")
        assert not proc.returncode and "\nSTOPPED\n" in log, (mode, log[-900:])
        assert not re.search("Kernel panic|Oops:|BUG:|WARNING:|I/O error|CFI failure", log), log[-900:]
        assert "HOUJI-STORAGE: " + expected + "\n" in log, (mode, log[-900:])
        if mode == "normal":
            assert "RESULT 0\n0:4608:8192\n0:256:4096\n" in log, log[-900:]
            assert "REPEAT 1\nEXTENTS_OK\n" in log, log[-900:]
        else:
            assert "READY" not in log and "RESULT 1\n" in log, log[-900:]
        print("PASS", mode, expected, "disk unchanged", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    parser.add_argument("--kernel", type=Path, required=True)
    parser.add_argument("--ramdisk", type=Path, required=True)
    args = parser.parse_args()
    if not args.qemu:
        parser.error("QEMU unavailable")
    for case, want in {"normal": "READY masks=2 samples=6", "duplicate": "STOP duplicate",
                       "disabled": "STOP overlay", "foreign": "STOP geometry", "short": "STOP geometry",
                       "wrong_bus": "STOP geometry",
                       "previous": "STOP previous", "overlap": "STOP overlap", "short_read": "STOP samples",
                       "nonzero": "STOP samples", "missing": "STOP missing"}.items():
        run(args, case, want)
