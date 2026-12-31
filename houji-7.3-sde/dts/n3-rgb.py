#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Generate a separate Houji RGB diagnostic from the matching stock SPR tree."""
import argparse
import hashlib
from pathlib import Path
import runpy
import struct

CI = Path(__file__).resolve().parents[2] / "houji-7.3/ci"
fdt = runpy.run_path(str(CI / "rename-nodes.py"))
PANEL = "dsi_n3_42_0d_0a_dsc_cmd"
SPR = "qcom,spr-pack-type"
TIMINGS = "qcom,mdss-dsi-display-timings"
ON = "qcom,mdss-dsi-on-command"
VERSION = "qcom,mdss-dsc-version"
CHROMA = "qcom,src-chroma-format"
FPS = [120, 60, 40, 30, 24, 120, 120, 90, 120, 120, 120]
BOARD = "sm8650-xiaomi-houji"
KGSL = {
    "kgsl_3d0": "/soc@0/qcom,kgsl-3d0@3d00000",
    "kgsl_msm_iommu": "/soc@0/qcom,kgsl-iommu@3da0000",
    "gen7_gmu": "/soc@0/qcom,gmu@3d68000",
}

# DCS 0x70 takes PPS bytes 0..93. Match SDE's later 128-byte PPS exactly.
# tests/test-n3-rgb.py recomputes this vector using the actual driver.
RGB_PPS = bytes.fromhex("""
    110000ab30800a6e04b0001e02580258 0200022c0020030a0008000c0350030d
    180010f007102000060f0f330e1c2a38 465462697077797b7d7e010222002a40
    2abe3afc3afa3af83b383b783bb64bf6 4c344c745c748cf4000000000000
""")

# The two complete batches marked "DDIC spr bypass" in the pinned N3 table.
# Keep the page selects and 65 06 offset, as in the upstream Houji patch 0053.
SPR_BATCH = bytes.fromhex("""
    39000040000003 f0aa10
    3900004000000e bd10023146758ab90132457689ba
    39000040000003 f0aa17
    15000040000002 b011
    39000040000007 c0210034203104
    15000040000002 6506
    15000000000002 bfff
    39000040000003 f0aa10
    15000000000002 b600
""")
# Move the two end-of-batch flags from BF and B6 to their last surviving commands.
RGB_BATCH = bytes.fromhex("""
    39000040000003 f0aa10
    39000040000003 f0aa17
    15000000000002 6506
    39000000000003 f0aa10
""")


def require(ok, what):
    if not ok:
        raise ValueError(f"N3 RGB: {what}")


def read(path):
    raw = path.read_bytes()
    attrs = fdt["props"](raw, {})
    counts = [token for token, _, _ in fdt["tokens"](raw)]
    require(counts.count(1) == len(attrs) and counts.count(3) == sum(map(len, attrs.values())),
            f"{path}: duplicate node or property")
    tree = {node.decode(): {k.decode(): v for k, v in a.items()} for node, a in attrs.items()}
    start, _, reserved = struct.unpack_from(">3I", raw, 8)
    return tree, raw[reserved:start]


def records(data):
    pos = 0
    while pos < len(data):
        h = data[pos:pos + 7]
        require(len(h) == 7 and h[0] in (5, 0x15, 0x39) and h[3] in (0, 0x40), "invalid ON header")
        end = pos + 7 + int.from_bytes(h[5:7], "big")
        require(pos + 7 < end <= len(data), "invalid ON payload")
        yield data[pos:end]
        pos = end
    require(data and not h[3], "unterminated ON batch")


def rgb_commands(attrs):
    data = attrs[ON]
    cmds = list(records(data))
    # The panel's twelve gamma updates use command indices. They must not move.
    gamma = list(struct.iter_unpack(">III", attrs[ON + "-update"]))
    require(len(gamma) == 12, "unexpected gamma update count")
    for i, (reg, index, size) in enumerate(gamma):
        require(index == i + 24 and reg == 0xb0 + i == cmds[index][7] and
                len(cmds[index]) == size + 8, "gamma update index changed")

    pps, = [cmd for cmd in cmds if cmd[7] == 0x70]
    # The 7-byte header and 95-byte vendor PPS are identical in all 11 modes.
    require(hashlib.sha256(pps).hexdigest() == "1b5cc3289220e406d99213c0571cba1ea221096856288826b3feb3e3f7b62cf3",
            "unexpected vendor PPS")
    require(data.count(SPR_BATCH) == 1, "unknown or repeated SPR configuration")
    prefix, suffix = data.split(SPR_BATCH)
    require(len(list(records(prefix))) > 36 and pps in prefix, "bad SPR boundary")
    new = prefix.replace(pps, pps[:8] + RGB_PPS) + RGB_BATCH + suffix
    after = list(records(new))
    require(len(after) == len(cmds) - 5 and cmds[:36] == after[:36] and
            sum(not c[3] for c in cmds) == sum(not c[3] for c in after), "ON batch drift")
    return new


def cell(n):
    return struct.pack(">I", n)


def convert(tree, variant="sde"):
    symbols = tree["/__symbols__"]
    require(variant in ("sde", "kgsl-sde") and "/soc@0" in tree and "/__local_fixups__" not in tree,
            "use the original -@ DTB before node renaming")
    for label, path in KGSL.items():
        if variant == "kgsl-sde":
            require(path in tree and symbols.get(label) == path.encode() + b"\0", f"missing {label}")
        else:
            require(path not in tree and label not in symbols, f"unexpected {label} in standalone tree")
    root = symbols[PANEL][:-1].decode()
    panel = tree[root]
    require(panel.pop(SPR) == b"pentile\0" and panel["mi,panel-id"] == bytes.fromhex("00004e3300420d00"),
            "unexpected panel or SPR pack type")
    require(panel["qcom,mdss-dsi-bpp"] == cell(30) and panel["qcom,mdss-dsi-panel-type"] == b"dsi_cmd_mode\0"
            and panel["qcom,mdss-dsi-color-order"] == b"rgb_swap_rgb\0"
            and all(panel[f"qcom,mdss-dsi-lane-{lane}-state"] == b"" for lane in range(4)),
            "expected four-lane RGB101010 command mode")
    prefix = f"{root}/{TIMINGS}/"
    modes = [(n[len(prefix):], a) for n, a in tree.items() if n.startswith(prefix)]
    require(len(modes) == len(FPS), "expected 11 timings")
    for index, (name, attrs) in enumerate(modes):
        require(name.startswith("timing@") and "/" not in name and attrs["cell-index"] == cell(index), name)
        expected = {
            "mdss-dsi-panel-framerate": FPS[index], "mdss-dsi-panel-width": 1200,
            "mdss-dsi-panel-height": 2670, "mdss-dsc-version": 0x12, "mdss-dsc-scr-version": 0,
            "src-chroma-format": 1, "mdss-dsc-slice-width": 600, "mdss-dsc-slice-height": 30,
            "mdss-dsc-slice-per-pkt": 2, "mdss-dsc-bit-per-component": 10, "mdss-dsc-bit-per-pixel": 8,
            "mdss-dsi-panel-clockrate": 1150000000, "mdss-mdp-transfer-time-us": 7300,
        }
        for prop, value in expected.items():
            require(attrs[f"qcom,{prop}"] == cell(value), f"{name}: {prop}")
        require(attrs.get("qcom,src-color-space", cell(0)) == cell(0)
                and attrs[ON + "-state"] == b"dsi_lp_mode\0" and attrs["qcom,compression-mode"] == b"dsc\0"
                and attrs["qcom,mdss-dsc-block-prediction-enable"] == b"", name)
        attrs[ON] = rgb_commands(attrs)
        attrs[VERSION], attrs[CHROMA] = cell(0x11), cell(0)
    return modes


def render(modes, variant="sde"):
    yield f'#include "{BOARD}-{variant}.dts"'
    yield f"&{PANEL} {{"
    yield f"\t/delete-property/ {SPR};"
    yield f"\t{TIMINGS} {{"
    for name, attrs in modes:
        yield f"\t\t{name} {{"
        yield f"\t\t\t{VERSION} = <0x11>;"
        yield f"\t\t\t{CHROMA} = <0>;"
        yield f'\t\t\t{ON}-state = "dsi_lp_mode";'
        yield f"\t\t\t{ON} = ["
        for cmd in records(attrs[ON]):
            yield "\t\t\t\t" + cmd.hex(" ")
        yield "\t\t\t];"
        yield "\t\t};"
    yield "\t};"
    yield "};"


def main(operation, stock, rgb, variant="sde"):
    tree, reserved = read(stock)
    modes = convert(tree, variant)
    if operation == "generate":
        require(rgb.name == f"{BOARD}-{variant}-rgb.dts", f"expected distinct -{variant}-rgb.dts")
        rgb.write_text("\n".join(render(modes, variant)) + "\n", encoding="utf-8")
        return
    require(operation == "check", "expected generate or check")
    result, memory = read(rgb)
    require(reserved == memory and list(tree) == list(result), "node order or memory reservations changed")
    for node, attrs in tree.items():
        require(attrs == result[node], f"{node}: unexpected property changes")
    print(f"N3 RGB ({variant}): all 11 timings match DSC 1.1, 10 bpc / 8 bpp. Only SPR, DSC and ON data changed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("generate", "check"))
    parser.add_argument("stock", type=Path)
    parser.add_argument("rgb", type=Path)
    parser.add_argument("--variant", choices=("sde", "kgsl-sde"), default="sde")
    main(**vars(parser.parse_args()))
