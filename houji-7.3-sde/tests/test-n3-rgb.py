#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the N3 RGB diagnostic PPS against the exact SDE encoder sources."""
import os
from pathlib import Path
import re
import runpy
import shlex
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
msm = Path(sys.argv[1]) / "msm"
kernel = Path(sys.argv[2])


def extract(path, pattern):
    matches = re.findall(pattern, path.read_text(encoding="utf-8"), re.M)
    if len(matches) != 1:
        raise ValueError(f"{path}: expected one match for {pattern}, found {len(matches)}")
    return matches[0]


def fragments():
    header = kernel / "include/drm/display/drm_dsc.h"
    yield extract(header, r"^#define DSC_NUM_BUF_RANGES[\s\S]*?^struct drm_dsc_config \{[\s\S]*?^\};")
    for pattern in ("MSM_CHROMA_(?:420|422|444)", r"DSC_BP[CP]\(config\)"):
        yield "\n".join(re.findall(rf"^#define {pattern}\s+.*$",
                                   (msm / "msm_drv.h").read_text(encoding="utf-8"), re.M))
    yield extract(msm / "msm_drv.h", r"^struct msm_display_dsc_info \{[\s\S]*?^\};")
    yield extract(msm / "msm_drv.c", r"^int msm_get_src_bpc\([\s\S]*?^\}")
    panel = msm / "mi_disp/mi_panel_id.h"
    for pattern in (r"^#define N2_42_02_0A_PANEL_ID\s+.*$", r"^#define N3_42_0D_0A_PANEL_ID\s+.*$",
                    r"^static inline bool is_use_nvt_dsc_config\([\s\S]*?^\}"):
        yield extract(panel, pattern)
    yield extract(msm / "sde_dsc_helper.c", r"^#define SDE_DSC_PPS_SIZE[\s\S]+")


with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / ("n3-rgb.exe" if os.name == "nt" else "n3-rgb")
    (Path(tmp) / "n3-dsc.inc").write_text("\n".join(fragments()), encoding="utf-8")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1", "-Wall",
                    "-Werror", "-UNDEBUG", "-funsigned-char", "-I", tmp,
                    str(here / "n3-rgb.c"), "-o", str(exe)],
                   check=True)
    pps = bytes.fromhex(subprocess.check_output([str(exe)], text=True))
    expected = runpy.run_path(str(here.parent / "dts/n3-rgb.py"))["RGB_PPS"]
    if pps != expected + bytes(34):
        raise ValueError(f"N3 RGB: generated SDE PPS does not match DCS 0x70: {pps.hex()}")
    print("N3 RGB: SDE DSC 1.1 PPS matches all 94 bytes of DCS 0x70. Both modes use 1200 B/line.")
