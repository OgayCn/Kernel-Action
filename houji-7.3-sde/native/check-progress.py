#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Summarize one bounded pair of N3 samples. No pixels or per-frame attribution."""

import json
from pathlib import Path
import re
import sys

MASK = (1 << 32) - 1
KEYS = ("sample card v enc connector crtc wr_idx done_idx route_change skip reset empty fb changed "
        "start auto wr_cb done_cb idle wr_expired done_expired replay wr_pending done_pending underrun "
        "wr_irq done_irq release_id release_commit release_done release_error release_reset "
        "retire_id retire_commit retire_done retire_error retire_reset "
        "elapsed_ms").split()
PENDING = ("wr_pending", "done_pending")
SIGNALS = ("fb", "start", "wr_cb", "done_cb", "wr_irq", "done_irq", "release_commit", "release_done",
           "retire_commit", "retire_done")
EXCEPTIONS = ("reset", "idle", "wr_expired", "done_expired", "replay", "underrun",
              "release_error", "release_reset", "retire_error", "retire_reset")
UNTRACKED = ("auto", "empty", "skip")
ROUTE = ("card", "enc", "connector", "crtc", "wr_idx", "done_idx")
ROW = re.compile("HOUJI-CMD:" + "".join(" " + name + "=" + (r"(-?[0-9]{1,10})" if name in PENDING
                                                         else r"([0-9]{1,10})") for name in KEYS))


def parse(line, number):
    match = ROW.fullmatch(line)
    if not match:
        return None
    fields = dict(zip(KEYS, map(int, match.groups())))
    if any(n < 0 or n > (0x7fffffff if key in PENDING else MASK) for key, n in fields.items()):
        return None
    # drm_minor_alloc also permits primary nodes in the extended range.
    if (fields["sample"] != number or fields["v"] != 1 or
            64 <= fields["card"] < 192 or fields["card"] >= 1 << 20 or
            fields["release_id"] != fields["crtc"] or fields["retire_id"] != fields["connector"] or
            fields["wr_idx"] == fields["done_idx"] or max(fields["wr_idx"], fields["done_idx"]) > 0x7fffffff):
        return None
    ids = {fields[name] for name in ("connector", "crtc", "enc")}
    if len(ids) != 3 or 0 in ids:
        return None
    return fields


def analyze(data):
    # Caller passes only the two lines written together by one successful
    # invocation. Never search mixed boot logs for a pair of matching rows.
    invalid = {"status": "incomplete"}
    lines = data.splitlines()
    if len(lines) != 2:
        return invalid
    a, b = (parse(line, i) for i, line in enumerate(lines, 1))
    if not a or not b or a["elapsed_ms"] or not 1000 <= b["elapsed_ms"] <= 10000:
        return invalid
    if any(a[k] != b[k] for k in ROUTE) or a["route_change"] != b["route_change"]:
        return {"status": "route_changed"}

    # All event counts are u32, including the counters printed by the
    # driver's signed %d. A plausible wrap may occur during a short trial.
    diff = {k: (b[k] - a[k]) & MASK for k in (*SIGNALS, "changed", *EXCEPTIONS, *UNTRACKED)}
    result = {"elapsed_ms": b["elapsed_ms"], "route": {k: a[k] for k in ROUTE},
              "delta": diff, "earlier_exceptions": {k: a[k] for k in EXCEPTIONS if a[k]}}
    outstanding = any(any(t[k] != 0 for k in PENDING) or
                      t["release_commit"] != t["release_done"] or
                      t["retire_commit"] != t["retire_done"] for t in (a, b))
    # A loose sanity limit for this fixed 120 Hz panel, not an FPS verdict.
    maximum = (130 * b["elapsed_ms"] + 999) // 1000 + 2
    if any(n > maximum for n in diff.values()) or diff["changed"] > diff["fb"]:
        status = "inconsistent_or_reset"
    elif any(diff[k] for k in EXCEPTIONS):
        status = "completion_exception"
    elif outstanding:
        status = "outstanding_at_sample"
    elif any(diff[k] for k in UNTRACKED):
        status = "untracked_commits"
    elif len({diff[k] for k in SIGNALS}) != 1:
        status = "counts_differ"
    elif not diff["start"]:
        status = "no_progress_observed"
    elif diff["start"] == 1:
        status = "one_matching_commit"
    else:
        status = "matching_progress_with_irqs"
    return dict(status=status, **result)


def read_report(path):
    with Path(path).open("rb") as stream:
        data = stream.read(4097)
    if len(data) > 4096 or not data.isascii():
        return {"status": "incomplete"}
    return analyze(data.decode("ascii"))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: check-progress.py <one complete two-sample file>")
    print(json.dumps(read_report(sys.argv[1]), sort_keys=True))
