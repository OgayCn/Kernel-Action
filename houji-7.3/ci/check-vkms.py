#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Validate legacy and atomic DRM/PRIME runs on the GKI kernel's virtual display."""
from pathlib import Path
import re
import runpy
import sys

analyze = runpy.run_path(str(Path(__file__).resolve().parents[2] / "houji-7.3-sde/diag/analyze.py"))


def check(log, *, atomic=False):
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
    if atomic:
        i = messages.index("set the virtual display mode")
        require(messages[i] not in log, "legacy modeset in atomic run")
        messages[i:i+1] = ["ATOMIC TEST_ONLY ok primary XR24 full frame",
                           "ATOMIC modeset complete, nonblocking flips with OUT_FENCE_PTR"]
        messages.insert(-2, "ATOMIC verified commits=240 sync_files=240 matching_events=240")
        require([s for s in log.splitlines() if s.startswith("KMS-TEST: ATOMIC ")] ==
                ["KMS-TEST: " + m for m in messages if m.startswith("ATOMIC ")],
                "missing, repeated or inconsistent atomic evidence")
    else:
        require("KMS-TEST: ATOMIC" not in log, "atomic messages in legacy run")
    markers = [item for line in log.splitlines() if "KMS-TEST: " in line
               for item in dict.fromkeys(messages) if item in line]
    require(markers == messages, "incomplete or repeated sequence")
    done = "HOUJI-INIT: VKMS ATOMIC ok" if atomic else "HOUJI-INIT: VKMS PRIME ok"
    require(log.count(done) == 1 and done in log.partition("KMS-TEST: DMABUF PASSED")[2],
            "no clean exit")
    flips = list(analyze["FLIPS"].finditer(log))
    require(len(flips) == 1 and analyze["valid_flips"](flips[0]), "unexpected vblanks")
    timing, error = analyze["cadence"](log, "", int(flips[0][3]))
    require(timing and not error and " final_y=2570 height=24" in log,
            "invalid cadence or last scan line")
    return timing


def check_pair(log):
    marker = "HOUJI-INIT: VKMS ATOMIC start"
    if (log.count(marker) != 1 or log.count("KMS-TEST: ATOMIC verified ") != 1 or
            log.count("HOUJI-INIT: VKMS ATOMIC ok") != 1 or log.count("HOUJI-INIT: VKMS PRIME ok") != 1):
        raise ValueError("VKMS: missing or repeated atomic trial")
    legacy, atomic = log.split(marker)
    return check(legacy), check(atomic, atomic=True)


if __name__ == "__main__":
    legacy, atomic = check_pair(Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace"))
    print("VKMS: 240 legacy flips,", legacy["intervals"], "intervals, 240 atomic flips,",
          atomic["intervals"], "intervals, 240 matching sync_file timestamps")
