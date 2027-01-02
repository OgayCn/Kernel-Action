#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Test marker validation separately from the module and guest checks."""
from pathlib import Path
from runpy import run_path

verify = run_path(str(Path(__file__).with_name("vm.py")))["verify"]


def reject(log, combined):
    try:
        verify(log, combined)
    except AssertionError:
        return
    raise AssertionError("accepted incomplete guest evidence")


def markers(combined):
    out = []
    if combined:
        for mode in ("automatic", "explicit"):
            out.append(f"HOUJI-LOOKUP: {mode} loaded zsmalloc and zram")
    n = 3 if combined else 2
    for i in (1, 2):
        out.append(f"HOUJI-CAPS: round {i} verified {n} bindings {n} removals {n} groups of 21 {n} ring tests {n} point tests")
        out.append(f"HOUJI-VM: round {i} complete")
    out.append("HOUJI-VM: PASS")
    return out


def main():
    for combined in (False, True):
        messages = markers(combined)
        # Keep space for diagnostics within the default ten-message burst.
        assert len(messages) <= 7
        # The peer logs in kernel context, outside the userspace kmsg budget.
        follow = "HOUJI-FOLLOW: defer on off on reattach off released"
        lines = ["Linux version 7.3.6-android18-houji-test", *messages,
                 *([follow] * (6 if combined else 4)), "reboot: Power down"]
        log = "\n".join(lines)
        verify(log, combined)
        reject(log.replace(follow, "", 1), combined)
        reject(log + "\n" + follow, combined)
        reject(log, not combined)
        for line in lines:
            reject(log.replace(line, ""), combined)
        for message in messages:
            reject(log + "\n" + message, combined)
        expected = 3 if combined else 2
        reject(log.replace("groups of 21", "groups of 16", 1), combined)
        for key in ("bindings", "removals", "groups", "ring tests", "point tests"):
            reject(log.replace(f"{expected} {key}", f"0 {key}", 1), combined)
        for bad in ("WARNING:", "Call trace:", "HOUJI-VM: FAIL", "Unknown symbol x"):
            reject(log + "\n" + bad, combined)
    print("PASS guest marker validation: missing, duplicate, incorrect counts and kernel diagnostics")


if __name__ == "__main__":
    main()
