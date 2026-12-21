#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""CI-only entry point. Do not export a log line, a source path or a symbol name."""
import json
import os
from pathlib import Path
import re
import sys

from preflight import MANIFEST, FRAGMENT, PATCHES
from strict_report import collect, check, VARIANTS


# Fixed categories are hints for triage, not a diagnosis or a passed check.
HINTS = (
    ("workspace", rb"no space left on device|disk quota exceeded|out of memory"),
    ("dependency", rb"error downloading|failed to fetch|unable to download"),
    ("config", rb"check_defconfig|defconfig.*(mismatch|failed)|post_defconfig.*error"),
    ("protected_exports", rb"protected export[s ]|protected_exports_list.*(failed|invalid)"),
    ("module_order", rb"modules[.]order.*(mismatch|differ|failed)|module list.*(differ|mismatch)"),
    ("strict_kmi", rb"(kmi_symbol_list_strict|compare_to_symbol_list).*failed|symbols missing from"),
    ("modpost", rb"error: modpost"),
    ("abi_diff", rb"abi differences|abi changes|abi.*(incompatible|not compatible)"),
    ("compile", rb"[^ ]+\.[ch]:[0-9]+:[0-9]+: (fatal )?error:"),
)


def hint(log):
    if not log.is_file() or log.is_symlink():
        return "no_log"
    with log.open("rb") as fh:
        for raw in fh:
            line = raw[:8192].lower()
            for label, pattern in HINTS:
                if re.search(pattern, line):
                    return label
    return "unclassified"


def summarize(status):
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    sha = os.environ["GITHUB_SHA"]
    variant = os.environ["VARIANT"]
    check(variant in VARIANTS and re.fullmatch("[a-f0-9]{40}", sha), "invalid revision")
    doc = collect(Path("out/strict"), variant, status, Path("common"))
    doc.update(commit=sha, run=int(os.environ["GITHUB_RUN_ID"]),
               attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),
               manifest_sha256=MANIFEST, fragment_sha256=FRAGMENT,
               reviewed_series_sha256=PATCHES,
               first_log_hint=hint(temp / "kleaf.log") if status else None)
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
