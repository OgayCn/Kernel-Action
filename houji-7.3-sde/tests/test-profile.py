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
rename = runpy.run_path(str(diag.parents[1] / "houji-7.3/ci/rename-nodes.py"))["rebuild"]
root = Path(sys.argv[1])
count = 0
with tempfile.TemporaryDirectory() as tmp:
    vendor = Path(tmp) / "vendor_boot.img"
    for tag, profile in (("sde", "display"), ("kgsl-sde", "coexist")):
        base = "sm8650-xiaomi-houji-" + tag
        before = root / (base + ".dtb")
        after = root / (base + "-rgb.dtb")
        soc = {b"soc@0": b"soc"}
        usb = {b"usb@a600000": b"dwc3@a600000"}
        variants = [before, after]
        for path, changes in ((before, soc | usb), (after, soc), (after, usb), (after, soc | usb)):
            new = Path(tmp) / (tag + str(len(variants)) + ".dtb")
            new.write_bytes(rename(path.read_bytes(), changes))
            variants.append(new)
        expected = variants[-1] if profile == "coexist" else after
        for installed in variants:
            payload = installed.read_bytes()
            header = bytearray(4096)
            struct.pack_into("<8sII", header, 0, b"VNDRBOOT", 4, 4096)
            struct.pack_into("<I", header, 2100, len(payload))
            vendor.write_bytes(header + payload + bytes(-len(payload) % 4096))
            for given in variants:
                for mode in ("display", "coexist", "other"):
                    good = given == installed == expected and mode == profile
                    try:
                        check(mode, given, vendor)
                    except ValueError:
                        if good:
                            raise
                        count += 1
                    else:
                        if not good:
                            raise AssertionError((mode, given, installed))
assert count == 214
print(f"PASS {count} invalid display packaging combinations rejected")
