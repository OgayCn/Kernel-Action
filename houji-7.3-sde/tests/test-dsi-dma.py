#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host regression test for the patched SDE source. No device or kernel boot required."""
from pathlib import Path
import argparse
import os
import re
import runpy
import shlex
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sde", type=Path, help="patched display-drivers root")
parser.add_argument("kernel", type=Path, help="prepared Android common tree")
parser.add_argument("--dts", type=Path, help="directory containing the N3 include files")
parser.add_argument("--dtb", type=Path, help="replay the compiled display DTB instead of the vendor includes")
args = parser.parse_args()
msm = args.sde / "msm"
dsi = msm / "dsi"
drm = args.kernel / "drivers/gpu/drm"
dts = args.dts or args.kernel / "arch/arm64/boot/dts/qcom/sde"
mipi = args.kernel / "include/drm/drm_mipi_dsi.h"
n3 = "dsi-panel-n3-42-0d-0a-dsc-cmd"


def fragment(path, pattern):
    """Extract complete definitions and reject missing or duplicate matches."""
    code = path.read_text(encoding="utf-8")
    matches = list(re.finditer(pattern, code, re.M))
    if len(matches) != 1:
        raise ValueError(f"{path}: expected one match of {pattern}, got {len(matches)}")
    match = matches[0]
    return f'#line {code.count(chr(10), 0, match.start()) + 1} "{path.name}"\n{match[0]}\n'


def definitions():
    yield fragment(dsi / "dsi_ctrl_hw.h", r"^enum dsi_ctrl_version \{[\s\S]*?^\};")
    for path, names in [
        (mipi, ["mipi_dsi_msg", "mipi_dsi_packet"]),
        (dsi / "dsi_defs.h", ["dsi_cmd_desc"]),
        (dsi / "dsi_ctrl_hw.h", ["dsi_ctrl_cmd_dma_info", "dsi_ctrl_cmd_dma_fifo_info"]),
    ]:
        for name in names:
            yield fragment(path, rf"^struct {name} \{{[\s\S]*?^\}};")
    for path, prefix in [
        (dsi / "dsi_ctrl.h", "DSI_CTRL_CMD_|DSI_CTRL_MAX_CMD_FIFO_|DSI_EMBEDDED_MODE_"),
        (dsi / "dsi_ctrl_hw.h", "DSI_CTRL_HW_CMD_WAIT_FOR_TRIGGER"),
        (dsi / "dsi_ctrl_hw_cmn.c", "DSI_VBIF_CTRL_PRIORITY"),
        (dsi / "dsi_ctrl_reg.h", r"DSI_(?:COMMAND_MODE_DMA_CTRL|DMA_FIFO_CTRL|DMA_CMD_OFFSET|"
                                 r"DMA_CMD_LENGTH|VBIF_CTRL|CMD_MODE_DMA_SW_TRIGGER|"
                                 r"STATUS|INT_CTRL|FIFO_STATUS)\b"),
        (dsi / "dsi_panel.h", "MIPI_DSI_MSG_"),
        (mipi, "MIPI_DSI_MSG_USE_LPM"),
        (msm / "msm_gem.h", "MSM_BO_EXTBUF"),
    ]:
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.match(rf"^#define\s+(?:{prefix})", line):
                yield line + "\n"


def functions():
    # Driver bodies are used verbatim. Keep only host API stubs in the harness.
    for path, names in [
        (msm / "msm_drv.h", ["msm_display_resume_and_get"]),
        (msm / "msm_atomic.c", ["msm_commit_get_power", "msm_commit_put_power"]),
        (msm / "msm_gem.c", ["use_pages", "msm_local_dma_map", "get_pages",
                             "put_pages", "msm_gem_begin_cmd_write", "msm_gem_sync"]),
        (drm / "drm_mipi_dsi.c", ["mipi_dsi_create_packet"]),
        (dsi / "dsi_panel.c", ["dsi_panel_create_cmd_packets"]),
        (dsi / "dsi_display.c", ["dsi_display_set_cmd_tx_ctrl_flags"]),
        (dsi / "dsi_ctrl.c", ["dsi_ctrl_copy_and_pad_cmd", "dsi_message_validate_tx_mode",
                              "dsi_kickoff_msg_tx", "dsi_discard_cmd_batch", "dsi_message_tx",
                              "dsi_set_max_return_size", "dsi_parse_short_read1_resp",
                              "dsi_parse_short_read2_resp", "dsi_parse_long_read_resp",
                              "dsi_message_rx", "dsi_ctrl_transfer_cleanup", "dsi_ctrl_transfer_prepare",
                              "dsi_ctrl_cmd_transfer", "dsi_ctrl_post_cmd_transfer",
                              "dsi_ctrl_transfer_unprepare"]),
        (dsi / "dsi_display.c", ["dsi_display_wake_up", "dsi_display_broadcast_cmd",
                                 "dsi_host_transfer_sub"]),
    ]:
        for name in names:
            yield fragment(path, rf"^[\w][\w *]*\b{name}\([^;{{}}]*\)\s*\{{[\s\S]*?^\}}")


def read_dtsi(path, prop, count):
    source = re.sub(r"/\*.*?\*/|//[^\n]*", "", path.read_text(encoding="utf-8"), flags=re.S)
    sets = re.findall(rf"{re.escape(prop)}\s*=\s*\[(.*?)\];", source, re.S)
    if len(sets) != count:
        raise ValueError(f"{path}: {prop}: expected {count} instances, found {len(sets)}")
    states = re.findall(rf'{re.escape(prop)}-state\s*=\s*"([^"]+)"\s*;', source)
    if states != ["dsi_lp_mode"] * count:
        raise ValueError(f"{path}: {prop}: expected {count} LP command sets, found {states}")
    return [bytes.fromhex(raw) for raw in sets]


def read_dtb(path):
    ci = Path(__file__).resolve().parents[2] / "houji-7.3/ci"
    props = runpy.run_path(str(ci / "rename-nodes.py"))["props"]
    tree = props(path.read_bytes(), {})
    corners, commands = set(), []
    for attrs in tree.values():
        corner, on = b"mi,mdss-dsi-round-corner-on-command", b"qcom,mdss-dsi-on-command"
        if on not in attrs and corner not in attrs:
            continue
        for key in (corner, on):
            if not attrs.get(key) or attrs.get(key + b"-state") != b"dsi_lp_mode\0":
                raise ValueError(f"{path}: invalid {key!r} in compiled N3 timing")
        corners.add(attrs[corner])
        commands.append(attrs[on])
    if len(corners) != 1 or len(commands) != 11:
        raise ValueError(f"{path}: expected one shared round corner set and 11 ON sets")
    return [*corners, *commands]


def n3_vectors(sets):
    for data in sets:
        ends, expected = [], bytearray()
        first = None
        pos = 0
        while pos < len(data):
            header = data[pos:pos + 7]
            if len(header) != 7:
                raise ValueError("truncated N3 command header")
            kind, _, channel, flags, _, hi, lo = header
            length = hi * 256 + lo
            payload = data[pos + 7:pos + 7 + length]
            if len(payload) != length or kind not in (0x05, 0x15, 0x39) or length > 256:
                raise ValueError("unexpected N3 panel packet")
            # Independent Qualcomm embedded packet encoding, including FF padding.
            fields = bytes([lo, hi]) if kind == 0x39 else payload.ljust(2, b"\0")
            end = 0 if flags & 0x40 else 0x80
            expected.extend(fields + bytes([kind | channel << 6, end | (0x40 if kind == 0x39 else 0)]))
            if kind == 0x39:
                expected.extend(payload + b"\xff" * (-length % 4))
            ends.append(len(expected) if end else 0)
            pos += length + 7
            if end and first is None:
                first = (pos, len(ends), len(expected))
        if not ends or not ends[-1]:
            raise ValueError("unterminated N3 batch")
        yield data, ends, expected, first


def vectors():
    if args.dtb:
        sets = read_dtb(args.dtb)
    else:
        sets = read_dtsi(dts / f"{n3}-common.dtsi", "mi,mdss-dsi-round-corner-on-command", 1)
        sets += read_dtsi(dts / f"{n3}.dtsi", "qcom,mdss-dsi-on-command", 11)
    for i, (data, ends, expected, first) in enumerate(n3_vectors(sets)):
        size, records, dma_len = first
        if (records, dma_len) != ((36, 432) if i else (2, 12)):
            raise ValueError(f"N3 set {i}: unexpected first submission: {first}")
        if not i and size != len(data):
            raise ValueError("N3 round corner must be a single submission")
        for label, buf in (("input", data), ("expect", expected)):
            yield f"static const u8 {label}{i}[] = {{" + ",".join(map(str, buf)) + "};\n"
        yield f"static const u32 ends{i}[] = {{" + ",".join(map(str, ends)) + "};\n"
        yield f"replay(input{i}, sizeof(input{i}), {len(ends)}, ends{i}, expect{i}, sizeof(expect{i}));\n"
        if i:
            yield f"startup(input0, sizeof(input0), input{i}, {size}, expect{i});\n"


with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    for name, parts in [("types", definitions()), ("driver", functions()), ("vectors", vectors())]:
        (out / f"{name}.inc").write_text("".join(parts), encoding="utf-8")
    # The panel sender has two signatures selected by MI_DISPLAY_MODIFY.
    panel = fragment(dsi / "dsi_panel.c", r"^#ifdef MI_DISPLAY_MODIFY\nint dsi_panel_tx_cmd_set\([\s\S]*?^\}")
    hw = fragment(dsi / "dsi_ctrl_hw_cmn.c", r"^void dsi_ctrl_hw_cmn_kickoff_command\([\s\S]*?^\}")
    (out / "startup.inc").write_text(panel + hw, encoding="utf-8")
    binary = out / ("test.exe" if os.name == "nt" else "test")
    hostcc = shlex.split(os.getenv("HOSTCC", "cc"))
    subprocess.run([*hostcc, "-std=gnu11", "-O1", "-UNDEBUG", "-funsigned-char", "-Wall", "-Werror",
                    "-Wno-sign-compare", "-Wno-unused-but-set-variable", "-I", tmp,
                    str(Path(__file__).with_name("dsi-dma-test.c")), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=10)
