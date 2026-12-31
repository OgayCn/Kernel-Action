#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Refuse an RGB diagnostic if its installed DTB and its userspace disagree."""
from pathlib import Path
import runpy
import struct
import sys

n3 = runpy.run_path(str(Path(__file__).resolve().parents[1] / "dts/n3-rgb.py"))
require = n3["require"]


def check(profile, dtb, vendor):
    require(profile in ("display", "coexist"), "unknown diagnostic profile")
    raw = dtb.read_bytes()
    image = vendor.read_bytes()
    require(image[:8] == b"VNDRBOOT" and struct.unpack_from("<2I", image, 8) == (4, 4096)
            and struct.unpack_from("<I", image, 24)[0] == 0, "vendor boot layout")
    require(struct.unpack_from("<I", image, 2100)[0] == len(raw)
            and image[4096:4096 + len(raw)] == raw, "vendor boot DTB mismatch")
    tree, _ = n3["read"](dtb)
    require(tree[""]["model"] == b"Xiaomi 14\0" and "/soc@0" in tree
            and tree["/sde-holder"]["status"] == b"disabled\0", "wrong board")
    sym = tree["/__symbols__"]
    for label, path in n3["KGSL"].items():
        if profile == "coexist":
            require(sym.get(label) == path.encode() + b"\0"
                    and tree[path].get("status", b"okay\0") == b"okay\0", label)
        else:
            require(label not in sym and path not in tree, label)
    for path in ("/soc@0/gpu@3d00000", "/soc@0/gmu@3d6a000"):
        expected = b"disabled\0" if profile == "coexist" else b"okay\0"
        require(tree[path].get("status", b"okay\0") == expected, path)
    panel = sym[n3["PANEL"]][:-1].decode()
    require(n3["SPR"] not in tree[panel], "stock SPR settings")
    timings = [a for path, a in tree.items() if path.startswith(panel + "/" + n3["TIMINGS"] + "/")]
    require(len(timings) == 11, "mode count")
    for attrs in timings:
        require(attrs[n3["VERSION"]] == n3["cell"](0x11) and attrs[n3["CHROMA"]] == n3["cell"](0),
                "RGB 4:4:4 DSC 1.1 required")
        payloads = [cmd[8:] for cmd in n3["records"](attrs[n3["ON"]]) if cmd[7] == 0x70]
        require(payloads == [n3["RGB_PPS"]], "unexpected N3 PPS")
    print(f"DISPLAY-DIAG {profile}: vendor_boot matches N3 RGB and GPU selection")


if __name__ == "__main__":
    check(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
