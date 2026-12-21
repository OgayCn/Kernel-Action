#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""CI-only entry point. Do not export a log line, a source path or a symbol name."""
import json
import os
from pathlib import Path
import re
import sys

from diagnose import diagnose
from preflight import MANIFEST, FRAGMENT, PATCHES
from strict_report import collect, check, VARIANTS


def summarize(status):
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    sha = os.environ["GITHUB_SHA"]
    variant = os.environ["VARIANT"]
    layout = os.environ["CHECKOUT_LAYOUT"]
    check(layout in ("directory", "file"), "unknown layout")
    check(variant in VARIANTS and re.fullmatch("[a-f0-9]{40}", sha), "invalid revision")
    doc = collect(Path("out/strict"), variant, status, Path("common"))
    doc.update(commit=sha, checkout_layout=layout, run=int(os.environ["GITHUB_RUN_ID"]),
               attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),
               manifest_sha256=MANIFEST, fragment_sha256=FRAGMENT,
               reviewed_series_sha256=PATCHES,
               first_log_hint=None)
    if status:
        info = diagnose(temp / "kleaf.log", temp / "kleaf-events.json")
        doc["diagnosis"] = info
        doc["first_log_hint"] = next(iter(info["signals"]), "unclassified")
        print("failure diagnostics", json.dumps(info, sort_keys=True))
    with (temp / "audit-summary.json").open("x", encoding="utf8") as output:
        json.dump(doc, output, indent=2, sort_keys=True)
        output.write("\n")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as output:
        output.write("summary_ready=yes\n")
    print("first_log_hint", doc["first_log_hint"], "checks", doc["problems"])
    return status or int(bool(doc["problems"]))


if __name__ == "__main__":
    try:
        code = summarize(int(sys.argv[1]))
    except Exception:
        sys.exit("Audit summary collection failed")
    sys.exit(code)
