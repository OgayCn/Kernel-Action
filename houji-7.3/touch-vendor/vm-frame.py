#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Extract only the patched report function and wire layout into a disposable build tree."""
from pathlib import Path
import re
import sys


def extract(text, start, end):
    assert text.count("\n"+start) == 1, start
    first = text.index("\n"+start)
    return text[first:text.index(end, first)+len(end)]+"\n"


def main(root, peer):
    vendor = root/"synaptics_tcm2"
    h = (vendor/"syna_tcm2.h").read_text()
    assert re.search(r"^#define TOUCH_ID\s+\(0\)$", h, re.M)
    assert "bool fod_finger;" in h and "u64 houji_frame_count;" in h
    layout = extract((vendor/"syna_xiaomi_driver.h").read_text(), "struct tp_frame {", "\n};")
    assert "char thp_frame_buf[];" in layout
    report = extract((vendor/"syna_xiaomi_driver.c").read_text(),
                     "int syna_tcm_report_thp_frame(", "\n}")
    check = (root/"houji-frame.h").read_text()
    constants = re.findall(r"^#define HOUJI_N3_.*", check, re.M)
    assert len(constants) == 2
    check = extract(check, "static int houji_n3_check(", "\n}")
    # The reduced input below is private to this translation unit. No TCM object
    # is shared with the driver. Use the original timing, copy and publish calls.
    report = report.replace("\nint syna_tcm_report_thp_frame(", "\nstatic int vm_report(")
    assert report.count("TOUCH_ID") == 2 and report.count("LOGE(") == 1
    report = report.replace("TOUCH_ID", "(0)").replace("LOGE(", "pr_err(")
    assert "notify_raw_data_update((0));" in report and "houji_frame_count++" in report
    with (peer/"vm-frame.inc").open("x", encoding="utf8", newline="\n") as out:
        out.write("\n".join(constants)+"\n"+layout+check+report)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
