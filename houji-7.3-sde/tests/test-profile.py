#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the packaging check on real DTBs and simulated vendor_boot v4 images."""
from pathlib import Path
import runpy
import struct
import sys
import tempfile

diag = Path(__file__).resolve().parents[1] / "diag"
check = runpy.run_path(str(diag / "check-profile.py"))["check"]
root = Path(sys.argv[1])
count = 0
with tempfile.TemporaryDirectory() as tmp:
    vendor = Path(tmp) / "vendor_boot.img"
    for tag, profile in (("sde", "display"), ("kgsl-sde", "coexist")):
        base = "sm8650-xiaomi-houji-" + tag
        before = root / (base + ".dtb")
        after = root / (base + "-rgb.dtb")
        for installed in (before, after):
            payload = installed.read_bytes()
            header = bytearray(4096)
            struct.pack_into("<8sII", header, 0, b"VNDRBOOT", 4, 4096)
            struct.pack_into("<I", header, 2100, len(payload))
            vendor.write_bytes(header + payload + bytes(-len(payload) % 4096))
            for given in (before, after):
                for mode in ("display", "coexist", "other"):
                    good = given == installed == after and mode == profile
                    try:
                        check(mode, given, vendor)
                    except ValueError:
                        if good:
                            raise
                        count += 1
                    else:
                        if not good:
                            raise AssertionError((mode, given, installed))
assert count == 22
print(f"PASS {count} invalid display packaging combinations rejected")
