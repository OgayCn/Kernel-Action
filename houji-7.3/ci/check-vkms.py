#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Validate one userspace DRM/PRIME run on the GKI kernel's virtual display."""
from pathlib import Path
import re
import runpy
import sys

analyze = runpy.run_path(str(Path(__file__).resolve().parents[2] / "houji-7.3-sde/diag/analyze.py"))


def check(log):
    def require(value, what):
        if not value:
            raise ValueError(f"VKMS: {what}")

    require(not re.search(r"KMS-TEST: .*?(?:TIMEOUT|FAILED|COEXIST|msm_drm)", log),
            "error or wrong mode")
    messages = ["VKMS Virtual 1200x2670 at 60 Hz",
                "DMABUF CPU writes to qcom,system, linear XR24 1200x2670 pitch=4800 bytes=12816384",
                "DMABUF allocate", "DMABUF import PRIME", "DMABUF add linear framebuffer",
                "DMABUF allocate", "DMABUF import PRIME", "DMABUF add linear framebuffer",
                "XR24 pitch=4800,4800", "set the virtual display mode", "240 flips in ",
                "marker row update us", "DRM sequence first=", "DRM intervals us n=",
                "VKMS CPU writes and virtual DRM events only", "DMABUF PASSED"]
    markers = [item for line in log.splitlines() if "KMS-TEST: " in line
               for item in dict.fromkeys(messages) if item in line]
    require(markers == messages, "incomplete or repeated sequence")
    require("HOUJI-INIT: VKMS PRIME ok" in log.partition("KMS-TEST: DMABUF PASSED")[2],
            "no clean exit")
    flips = list(analyze["FLIPS"].finditer(log))
    require(len(flips) == 1 and analyze["valid_flips"](flips[0]), "unexpected vblanks")
    timing, error = analyze["cadence"](log, "", int(flips[0][3]))
    require(timing and not error and " final_y=2570 height=24" in log,
            "invalid cadence or last scan line")
    return timing


if __name__ == "__main__":
    times = check(Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace"))
    print("VKMS: two 1200x2670 PRIME buffers, 240 DRM events and",
          times["intervals"], "timestamp intervals, clean exit")
