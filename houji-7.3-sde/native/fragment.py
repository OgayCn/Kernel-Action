#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Construct the open-source part of the normal-boot vendor ramdisk in memory.

No Android /init, fstab, boot configuration, device binaries or test stubs here.
This object is NOT an independent boot image.
"""
import argparse
import gzip
from pathlib import Path
import runpy
import stat
import struct

HERE = Path(__file__).resolve().parent
stage = runpy.run_path(str(HERE / "first-stage.py"))
common = runpy.run_path(str(HERE / "test-handoff.py"))
scripts = ("prepare.sh", "guard-storage.sh", "graphics-ready.sh", "sde-handoff.sh",
           "observe.sh", "touch-passive.sh", "report.sh", "stages.awk")
executables = ("houji/start", "houji/volume", "houji/bin/busybox")


def arm64_static(data):
    if data[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<HH", data, 16) not in ((2, 183), (3, 183)):
        raise ValueError("expected an arm64 executable")
    offset, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    if size != 56 or not 0 < count <= 128 or offset + size * count > len(data):
        raise ValueError("bad program headers")
    types = {struct.unpack_from("<I", data, offset+i*size)[0] for i in range(count)}
    if 1 not in types or 3 in types:
        raise ValueError("program must run without a dynamic linker")
    return data


def inputs(build, module_tree, rd, starter, volume):
    check = stage["check"]
    check["main"](build)
    release = (build / "release.txt").read_text().strip()
    files = stage["modules"](build, module_tree / "lib/modules" / release)
    files.update({"houji": None, "houji/bin": None, "houji/start": arm64_static(starter.read_bytes()),
                  "houji/volume": arm64_static(volume.read_bytes()),
                  "houji/bin/busybox": arm64_static(common["busybox"](rd))})
    for name in scripts:
        data = (HERE / name).read_bytes()
        if not data or b"\r" in data or b"\0" in data:
            raise ValueError(f"invalid script format: {name}")
        files["houji/"+name] = data
    for name in ("msm_kgsl.ko", "msm_drm.ko"):
        files["houji/"+name] = (build / name).read_bytes()
    return files


def inspect(data, expected):
    # Independently parse the finished cpio, including modes and boundaries.
    off = 0
    seen = set()
    while True:
        if data[off:off+6] != b"070701":
            raise ValueError("bad cpio header")
        fields = [int(data[p:p+8], 16) for p in range(off+6, off+110, 8)]
        off += 110
        end = off+fields[11]
        if fields[11] < 2 or data[end-1:end] != b"\0":
            raise ValueError("bad name")
        name = data[off:end-1].decode("ascii")
        off = (end+3) & ~3
        body = data[off:off+fields[6]]
        off = (off+fields[6]+3) & ~3
        if name == "TRAILER!!!":
            if off != len(data) or body or seen != set(expected):
                raise ValueError("trailing data or missing entries")
            return
        if name in seen or name not in expected or fields[2:5] != [0, 0, 1]:
            raise ValueError("unexpected cpio entry")
        seen.add(name)
        mode = stat.S_IFDIR | 0o755 if expected[name] is None else stat.S_IFREG | (0o755 if name in executables else 0o644)
        if fields[1] != mode or body != (expected[name] or b""):
            raise ValueError(f"wrong mode or content: {name}")


def build_fragment(files):
    data = gzip.decompress(common["archive"](files, executables=executables))
    inspect(data, files)
    return data


def validate(kernel):
    data = kernel.read_bytes()
    if data[56:60] != b"ARM\x64" or b"Linux version 7.3.6-android18-houji-" not in data:
        raise ValueError("wrong kernel")
    if b"houji_permissive=" in data or b"houji_hold_reboot=" in data:
        raise ValueError("legacy development overrides are not accepted")
    if b"HOUJI-NATIVE: starter-unavailable" not in data or b"/houji/start" not in data:
        raise ValueError("missing SM8650 trial init guard")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ["kernel", "module-tree", "ramdisk", "starter", "volume", "output"]:
        p.add_argument("--"+key, type=Path, required=True)
    args = p.parse_args()
    validate(args.kernel)
    files = inputs(args.kernel.parent, args.module_tree, args.ramdisk, args.starter, args.volume)
    blob = build_fragment(files)
    with args.output.open("xb") as out:
        out.write(blob)
    inspect(args.output.read_bytes(), files)
    print(f"Verified {len(files)} entries, {len(blob)} bytes, open-source fragment only")
