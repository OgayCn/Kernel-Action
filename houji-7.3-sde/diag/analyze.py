#!/usr/bin/env python3
"""Summarize DISPLAY-DIAG USB exports, one JSON object per argument in order.

Usage: python3 analyze.py one two
Pass directories containing report.txt, state-*.txt and optionally pstore/.
Each report stands alone. Never combine a previous boot with the current one.
No stage constitutes visual confirmation or permission to flash.
"""
import collections
import json
from pathlib import Path
import re
import sys


# Only emit known tags, register fields and warning labels. Never copy a path,
# arbitrary kernel text, task name, panel serial, address or packet payload.
FIELDS = {
    "before-kick": "status int fifo",
    "first-complete": "irq isr done mask int ctrl status fifo",
    "path": "clk_status dma_fifo vbif",
    "fetch": "dma_domain sg_match page_match mnoc_ib ebi_ib reg_vote",
    "MSM first-transfer": "done int ctrl status fifo",
    "MSM CCF Hz": "byte intf pixel esc",
    "MSM path": "clk_status dma_fifo vbif",
    "MSM trig": "trig dma len addr_matches lane phy_err timeout clk",
    "first-kick": "irq isr done mask int ctrl status fifo",
    "first-timeout": "irq isr done mask int ctrl status fifo",
    "first ISR": "status errors",
    "first packet": "type flags ctrl_flags",
    "parent routed DSI0": "irq",
    "pll0": "lock status cfg0 cfg1",
    "pll1": "lock status cfg0 cfg1",
    "CCF Hz": "pll_byte pll_dsi byte intf pixel esc",
    "trig": "trig dma len addr_matches lane phy_err timeout clk",
}
WARNING_SITES = {"update_lru", "devm_mipi_dsi_detach", "__setup_irq"}
FAULTS = {
    "vbif": r"houji VBIF (?:resume|suspend) failed|HOUJI-VBIF: [0-9]+ (?:busy |.*\brc=-[1-9])",
    "power_event": r"CRTC power callback registration failed|kms post init failed",
    "autorefresh": r"autorefresh write pointer poll failed",
    "panic_or_oops": r"Kernel panic|Unable to handle kernel|\bOops:|\bBUG:|CFI failure",
    "reset_gpio": r"panel-xiaomi-n3: Failed to get reset GPIO",
    "iommu": r"(?i)(?:smmu|iommu).*?(?:translation fault|unhandled context fault|trigger dump|context fault|permission fault)",
    "mapping": r"failed to map local GEM pages|no 32-bit display DMA aperture",
    "pll": r"lock failed, status=|DSI_PLL_\d+: lock failed\b",
    "dma_timeout": r"Command transfer failed",
    "missed_irq": r"dma_tx done but irq not triggered",
    "te": r"TE check failed|TE request_irq failed",
    "wr_ptr": r"wr_ptr_irq wait failed",
    "panel_dead": r"esd check failed report PANEL_DEAD",
    "commit": r"wait for commit done failed",
}
LINK_ERRORS = {"dma_timeout", "mapping", "pll", "missed_irq", "iommu", "wait_timeout", "vbif"}
VBIF = re.compile(
    r"HOUJI-VBIF: ([0-9]{1,3}) (suspend|resume) "
    + r"req=(0x[\da-f]{1,8}|0) ack=(0x[\da-f]{1,8}|0) clk=(0x[\da-f]{1,8}|0) -> "
    + r"req=(0x[\da-f]{1,8}|0) ack=(0x[\da-f]{1,8}|0) clk=(0x[\da-f]{1,8}|0) rc=(-?\d{1,6})\b"
)
FLIPS = re.compile(r"KMS-TEST: (\d{1,9}) flips in (\d{1,6}\.\d{1,3}) s, vblank counter moved by (-?\d{1,10})\b")
CARD = re.compile(r"KMS-TEST: /dev/dri/card[0-9]+ is msm_drm\b")
START = "display test START"
RELEASED = "upstream display driver released the hardware"
PASSED = "KMS events PASSED"


def trace_records(dmesg):
    records = []
    checks = set()
    for line in dmesg.splitlines():
        if "HOUJI-VBIF:" in line:
            sample = VBIF.search(line)
            if sample and len(records) < 32:
                before, after = ("pre_req", "pre_ack", "pre_clk"), ("req", "ack", "clk")
                values = dict(zip(before + after + ("rc",), (int(x, 0) for x in sample.groups()[2:])))
                values["port"] = int(sample[1])
                records.append(["VBIF " + sample[2], values])
                if any((values[key] & 1) != (sample[2] == "suspend") for key in ("req", "ack")):
                    checks.add("vbif_state_mismatch")
            elif not sample:
                checks.add("unparsed_vbif")
            continue
        if "HOUJI-MSM:" in line:
            record = "MSM " + line.split("HOUJI-MSM:", 1)[1].strip()
        elif "HOUJI-DSI:" in line:
            record = line.split("HOUJI-DSI:", 1)[1].strip()
        else:
            continue
        tag = next((name for name in FIELDS if record.startswith(name + ("=" if name.endswith("trig") else " "))), None)
        if not tag:
            continue
        fields = FIELDS[tag].split()
        data = {}
        for key, value in re.findall(r"(?:^|\s)([a-z0-9_]+)=(0x[\da-fA-F]{1,16}|-?[0-9]{1,20})(?=\s|$)", record):
            if key in fields:
                data[key] = int(value, 16 if value.startswith("0x") else 10)
        if len(data) != len(fields):
            checks.add("incomplete_record")
        if tag == "MSM first-transfer" and not data.get("done"):
            checks.add("upstream_not_completed")
        if tag == "fetch":
            for key in ("dma_domain", "sg_match", "page_match"):
                if data.get(key) == 0:
                    checks.add(key + "_zero")
        if len(records) < 32:
            records.append([tag, data])
        else:
            checks.add("extra_records")
        # Snapshots alone do not prove causality. In particular the first
        # interrupt can precede or follow the first kick's counter reads.
        prefix = "upstream_" if tag.startswith("MSM ") else ""
        for field, suspect in (("lock", 0), ("addr_matches", 0), ("irq", 0)):
            if data.get(field) == suspect:
                checks.add(prefix + field + "_zero")
        for field in ("errors", "phy_err", "timeout"):
            if data.get(field):
                checks.add(prefix + field + "_nonzero")
        if data.get("irq", 0) < 0:
            checks.add("invalid_irq")
    tags = {t for t, _ in records}
    if tags and not all(t.startswith("MSM ") for t in tags) and not {
        "first packet", "first-kick", "trig", "CCF Hz", "first ISR", "parent routed DSI0"
    } <= tags:
        checks.add("incomplete_trace")
    if len({d["irq"] for _, d in records if "irq" in d}) > 1:
        checks.add("irq_mismatch")
    return records, sorted(checks)


def cadence(pre, dmesg, moved):
    """Keep one copy of each complete kmstest summary. Never join split reports."""
    rows = []
    for section in (pre, dmesg):
        if not re.search(r"KMS-TEST: (?:XR24 pitch|marker row|DRM sequence|DRM intervals)", section):
            continue  # Older clients do not report event timing.
        seq = re.findall(
            r"KMS-TEST: DRM sequence first=(\d+) last=(\d+) delta 0=(\d+) 1=(\d+) 2=(\d+) 3=(\d+) "
            r"4\+=(\d+) back=(\d+) outside=(\d+) extra_vblanks=(\d+)\b", section)
        times = re.findall(
            r"KMS-TEST: DRM intervals us n=(\d+) mean=(\d+\.\d) min=(\d+) p50=(\d+) p95=(\d+) "
            r"max=(\d+) bad_time=(\d+)\b", section)
        draw = re.findall(
            r"KMS-TEST: marker row update us mean=(\d+\.\d) max=(\d+\.\d) final_y=(\d+) height=(\d+)\b", section)
        if not (len(seq) == len(times) == len(draw) == 1) or any(
                len(field) > 20 for match in (seq, times, draw) for field in match[0]):
            return None, "incomplete_cadence"
        rows.append((seq[0], times[0], draw[0]))
    if not rows:
        return None, None
    if len(set(rows)) != 1:
        return None, "conflicting_cadence"
    seq, times, draw = rows[0]
    first, last, zero, one, two, three, more, back, outside, extra = map(int, seq)
    n, mean, low, p50, p95, high, bad = [float(t) if "." in t else int(t) for t in times]
    draw_mean, draw_max = map(float, draw[:2])
    result = dict(gaps=[zero, one, two, three, more], extra_vblanks=extra, backwards=back,
                  outside=outside, bad_time=bad, intervals=n, mean_us=mean, min_us=low,
                  p50_us=p50, p95_us=p95, max_us=high, draw_mean_us=draw_mean, draw_max_us=draw_max)
    # Adjacent completions exclude vblanks before the first and after the last.
    valid = (n == one + two + three + more == 239 and not (zero or back or outside or bad)
             and first < 2**32 and last < 2**32 and (last - first) % 2**32 == n + extra
             and moved is not None and n + extra <= moved and extra >= two + 2*three + 3*more
             and (more or extra == two + 2*three) and 0 < low <= p50 <= p95 <= high
             and low <= mean <= high and draw_mean <= draw_max)
    return result, None if valid else "invalid_cadence"


def complete(section):
    """Require one ordered pass in one source. stdout and kmsg may overlap."""
    card = CARD.search(section)
    flips = FLIPS.search(section)
    if not card or not flips or int(flips[1]) != 240:
        return False
    # kmstest rounds time to two decimals. Its upper bound uses unrounded time.
    if not 240 <= int(flips[3]) <= (float(flips[2]) + 1.005) * 150:
        return False
    return (0 <= section.find(START) < section.find(RELEASED) < card.start() <
            flips.start() < section.find("KMS-TEST: PASSED:") < section.find(PASSED))


def signals(log):
    # Use the kernel copy of fault counters only. The first part of report.txt
    # also contains kmstest stdout and, on older builds, a deferred-probe list.
    pre, sep, dmesg = log.partition("=== dmesg")
    if not sep:
        dmesg, pre = log, ""
    trace, checks = trace_records(dmesg)
    warnings = collections.Counter()
    for line in dmesg.splitlines():
        if "WARNING: " in line:
            site = re.search(r" at (\w+)\+", line)
            warnings[site[1] if site and site[1] in WARNING_SITES else "unclassified"] += 1
    counts = {k: len(re.findall(expr, dmesg)) for k, expr in FAULTS.items()}
    if not counts["reset_gpio"] and re.search(FAULTS["reset_gpio"], pre):
        counts["reset_gpio"] = 1
    # A first-timeout snapshot can be followed by a late IRQ. Keep the
    # observation separate from the driver's Command transfer failed count.
    counts["wait_timeout"] = dmesg.count("HOUJI-DSI: first-timeout ")
    counts = {k: v for k, v in counts.items() if v}

    flips = FLIPS.search(dmesg) or FLIPS.search(pre)
    timing, problem = cadence(pre, dmesg, int(flips[3]) if flips else None)
    if problem:
        checks.append(problem)
    flip_fail = re.search(r"KMS-TEST: flip (\d{1,9}) FAILED", log)
    has_sde = bool(CARD.search(log))
    duplicate = ("=== dmesg" in dmesg or any(s.count(START) > 1 or len(FLIPS.findall(s)) > 1
                                          for s in (pre, dmesg)) or len(set(FLIPS.findall(log))) > 1)
    if counts.get("panic_or_oops"):
        result = "crash"
    elif duplicate:
        result = "multiple_or_conflicting_reports"
    elif counts.get("reset_gpio"):
        result = "upstream_panel_reset"
    elif START not in log:
        result = "no_test_start"
    elif RELEASED not in log:
        result = "handoff_incomplete"
    elif LINK_ERRORS.intersection(counts):
        result = "command_or_link_error"
    elif not has_sde:
        result = "vendor_card_unconfirmed"
    elif counts or "display test FAILED" in log or re.search(r"KMS-TEST: [^\n]*FAILED|\bHANGS\b", log):
        result = "output_error"
    elif not (complete(pre) or complete(dmesg)):
        result = "insufficient_evidence"
    elif checks or warnings:
        result = "kms_events_with_unresolved_checks"
    else:
        result = "kms_events_only"
    return dict(stage=result, visual="unverified", warnings=dict(warnings), errors=counts,
                vendor_card=has_sde, first_failed_flip=int(flip_fail[1]) if flip_fail else None,
                flips=int(flips[1]) if flips else None, vblank_delta=int(flips[3]) if flips else None,
                trace=trace, trace_checks=checks, cadence=timing)


def read(path):
    try:
        if path.is_file() and not path.is_symlink():
            return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return ""


def analyze(folder):
    folder = Path(folder)
    log = read(folder / "report.txt")
    state = [s for s in ("ready", "done", "review") if (folder / f"state-{s}.txt").is_file()]
    valid = len(state) == 1 and len(list(folder.glob("state-*.txt"))) == 1
    if valid:
        text = read(folder / f"state-{state[0]}.txt")
        valid = re.findall(r"^state: ([^\n]+)$", text, re.M) == state
        if state == ["done"]:
            expected = PASSED if PASSED in log else "display test FAILED"
            last = re.findall(r"^ *last result: ([^\n]+)", text, re.M)
            valid = valid and expected in log and len(last) == 1 and last[0].startswith(expected)
            if expected == PASSED:
                valid = valid and "screen: a display device exists" in text and "limited report" not in text
        else:
            valid = valid and START not in log
    protection = re.findall(r"write protection: read-only disks (\d{1,8}), rejected commands (\d{1,12})\b", log)
    previous = []
    # Older small disks put console/dmesg records at the root. Treat all
    # records as history; the same stack can appear in several files.
    records = list(folder.glob("*-ramoops-*.txt"))
    if not (folder / "pstore").is_symlink():
        records.extend((folder / "pstore").glob("*.txt"))
    for path in records:
        history = read(path)
        if "HOUJI-SDE" in history or re.search(FAULTS["panic_or_oops"], history):
            previous.append((signals(history)["stage"], "Kernel panic" in history))
    s = signals(log)
    s.update(states=state, state_valid=valid, previous_stages=sorted({k for k, _ in previous}),
             previous_panic=any(v for _, v in previous),
             readonly_disks=int(protection[0][0]) if len(protection) == 1 else None,
             rejected=int(protection[0][1]) if len(protection) == 1 else None)
    if not log.strip():
        s["stage"] = "report_unavailable"
    elif s["stage"] == "kms_events_only" and (
            state != ["done"] or not valid or "=== dmesg" not in log or
            s["readonly_disks"] != 6 or s["rejected"] != 0):
        s["stage"] = "kms_events_with_unresolved_checks"
    return s


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    unavailable = False
    for arg in sys.argv[1:]:
        try:
            summary = analyze(arg)
        except (OSError, ValueError):
            summary = {"stage": "report_unavailable", "visual": "unverified"}
        unavailable |= summary["stage"] == "report_unavailable"
        print(json.dumps(summary))
    sys.exit(int(unavailable))
