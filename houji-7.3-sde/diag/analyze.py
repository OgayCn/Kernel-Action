#!/usr/bin/env python3
"""Summarize DISPLAY-DIAG and combined KMS/KGSL USB exports, one JSON object per argument in order.

Usage: python3 analyze.py one two
Pass directories containing report.txt, state-*.txt and optionally pstore/.
Each report stands alone. Never combine a previous boot with the current one.
No stage constitutes visual confirmation or permission to flash.
"""
import collections
import json
from pathlib import Path
import re
import runpy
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
    "vblank": r"HOUJI-FLIP: vblank get failed|vblank event overflow|vblank enable failed",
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
EVENT = re.compile(
    r"KMS-TEST: event counters start=([0-9]{1,10}) end=([0-9]{1,10}) "
    r"first_change_flip=([0-9]{1,3}) last_change_flip=([0-9]{1,3}) same_seq_time=([0-9]{1,3}) "
    r"receipt_us n=([0-9]{1,3}) min=([0-9]{1,20}) p50=([0-9]{1,20}) "
    r"p95=([0-9]{1,20}) max=([0-9]{1,20})\r?$", re.M)
CARD = re.compile(r"KMS-TEST: /dev/dri/card[0-9]+ is msm_drm\b")
START = "display test START"
RELEASED = "upstream display driver released the hardware"
PASSED = "KMS events PASSED"
COMBINED = PASSED + " before and after KGSL open, check both phases by eye"
COEXIST = "KMS-TEST: COEXIST "
ATOMIC_START = "coexist KMS start PRIME ATOMIC"
OPEN = "coexist KGSL open START"
POWER = "coexist power starts total failed "
PREFLIGHT = ("coexist firmware check FAILED", "coexist board check FAILED", "coexist early script check FAILED")
EARLY = "HOUJI-SDE-EARLY: "
HANDOFF_START = "coexist handoff v1 /soc"
HANDOFF_RC = "coexist handoff returned "
HANDOFF_PHASES = ("board", "upstream", "console", "unbind", "release", "insmod", "vendor")
HANDOFF_ORDER = [
    HANDOFF_START, EARLY + "start board", EARLY + "start upstream",
    EARLY + r"upstream card[0-9]{1,6}-DSI-1",
    *(EARLY + "start " + phase for phase in HANDOFF_PHASES[2:]),
    EARLY + r"READY msm_drm (card[0-9]{1,6})-DSI-1 connected 1200x2670", HANDOFF_RC + "0",
]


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
        # DLN0_PHY_ERR bits interpreted by dsi.xml and MiCode's
        # dsi_ctrl_hw_cmn_get_error_status. Keep the raw nonzero notice too.
        if data.get("phy_err"):
            data["phy_err_defined"] = data["phy_err"] & 0x11111
            data["phy_err_other"] = data["phy_err"] & ~0x11111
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


def has_event_stats(*sources):
    # B28 also introduced the in-kernel sample. Do not treat a damaged
    # new report as legacy just because its userspace summary is missing.
    return any(re.search(r"KMS-TEST: event|first_change_flip=|receipt_us n=|HOUJI-FLIP: crtc=", s)
               for s in sources)


def event_stats(row, elapsed, moved, first, last, zero, bad):
    """Userspace receipt gaps include drawing and scheduling, not just scanout."""
    start, end, a, b, same, n, low, p50, p95, high = map(int, row)
    # Changes are numbered by the later flip of each adjacent pair, starting at 2.
    changes = 239 - zero
    positions = ((a == b == 0) if changes == 0 else
                 (2 <= a <= b <= 240 and 1 <= changes <= b - a + 1 and (a == b) == (changes == 1)))
    # Lower bound on the sum of 239 sorted gaps from the printed order statistics
    # at indices 0, 119, 227 and 238. Allow 5 ms for elapsed and 0.5 us per gap.
    minimum_us = 119 * low + 108 * p50 + 11 * p95 + high
    if not (max(start, first, last, end) < 2**32 and (end - start) % 2**32 == moved
            and (first - start) % 2**32 + (last - first) % 2**32 + (end - last) % 2**32 == moved
            and positions and same <= min(zero, bad) and n == 239 and low <= p50 <= p95 <= high
            and minimum_us <= round(float(elapsed) * 1e6) + 5000 + 120):
        return None
    return dict(start=start, end=end, first=first, last=last, first_change_flip=a, last_change_flip=b,
                same_seq_time=same, receipt_us=dict(n=n, min=low, p50=p50, p95=p95, max=high))


def cadence(pre, dmesg, moved):
    """Keep one copy of each complete kmstest summary. Never join split reports."""
    rows = []
    measured = has_event_stats(pre, dmesg)
    for section in (pre, dmesg):
        event = elapsed = None
        if measured:
            if "KMS-TEST:" not in section:
                continue  # A standalone QEMU transcript has just one source.
            markers = re.findall(r"KMS-TEST: ([0-9]+ flips|marker row|event|DRM sequence first|DRM intervals)", section)
            flips, sample = FLIPS.search(section), EVENT.search(section)
            if (markers != ["240 flips", "marker row", "event", "DRM sequence first", "DRM intervals"]
                    or not flips or not sample or int(flips[3]) != moved):
                return None, "incomplete_cadence"
            event, elapsed = sample.groups(), flips[2]
        elif not re.search(r"KMS-TEST: (?:XR24 pitch|marker row|DRM sequence|DRM intervals)", section):
            continue  # Older clients do not report event timing.
        seq = re.findall(
            r"KMS-TEST: DRM sequence first=(\d+) last=(\d+) delta 0=(\d+) 1=(\d+) 2=(\d+) 3=(\d+) "
            r"4\+=(\d+) back=(\d+) outside=(\d+) extra_vblanks=(\d+)\b", section)
        times = re.findall(
            r"KMS-TEST: DRM intervals us n=(\d+) mean=(\d+\.\d) min=(\d+) p50=(\d+) p95=(\d+) "
            r"max=(\d+) bad_time=(\d+)\b", section)
        if measured and not times:
            # A frozen event clock can leave zero usable DRM intervals.
            times = [("0", "0", "0", "0", "0", "0", bad) for bad in re.findall(
                r"KMS-TEST: DRM intervals unavailable, bad_time=([0-9]{1,3})\r?$", section, re.M)]
        draw = re.findall(
            r"KMS-TEST: marker row update us mean=(\d+\.\d) max=(\d+\.\d) final_y=(\d+) height=(\d+)\b", section)
        if not (len(seq) == len(times) == len(draw) == 1) or any(
                len(field) > 20 for match in (seq, times, draw) for field in match[0]):
            return None, "incomplete_cadence"
        rows.append((seq[0], times[0], draw[0], event, elapsed))
    if not rows:
        return None, None
    if len(set(rows)) != 1:
        return None, "conflicting_cadence"
    seq, times, draw, event, elapsed = rows[0]
    first, last, zero, one, two, three, more, back, outside, extra = map(int, seq)
    n, mean, low, p50, p95, high, bad = [float(t) if "." in t else int(t) for t in times]
    draw_mean, draw_max = map(float, draw[:2])
    result = dict(gaps=[zero, one, two, three, more], extra_vblanks=extra, backwards=back,
                  outside=outside, bad_time=bad, intervals=n, mean_us=mean, min_us=low,
                  p50_us=p50, p95_us=p95, max_us=high, draw_mean_us=draw_mean, draw_max_us=draw_max)
    if event:
        if not n:
            result.update(mean_us=None, min_us=None, p50_us=None, p95_us=None, max_us=None)
        stats = event_stats(event, elapsed, moved, first, last, zero, bad)
        if not stats:
            return result, "invalid_event_counters"
        result["event_counters"] = stats
    # Adjacent completions exclude vblanks before the first and after the last.
    valid = (n == one + two + three + more == 239 and not (zero or back or outside or bad)
             and first < 2**32 and last < 2**32 and (last - first) % 2**32 == n + extra
             and moved is not None and n + extra <= moved and extra >= two + 2*three + 3*more
             and (more or extra == two + 2*three) and 0 < low <= p50 <= p95 <= high
             and low <= mean <= high and draw_mean <= draw_max)
    return result, None if valid else "invalid_cadence"


def valid_flips(flips):
    # kmstest rounds time to two decimals. Its upper bound uses unrounded time.
    return (flips and int(flips[1]) == 240 and
            240 <= int(flips[3]) <= (float(flips[2]) + 1.005) * 150)


def complete(section):
    """Require one ordered pass in one source. stdout and kmsg may overlap."""
    card = CARD.search(section)
    flips = FLIPS.search(section)
    if not card or not valid_flips(flips):
        return False
    return (0 <= section.find(START) < section.find(RELEASED) < card.start() <
            flips.start() < section.find("KMS-TEST: PASSED:") < section.find(PASSED))


def early_handoff(copies):
    """Report the last observed phase, but require matching copies to certify release."""
    rows = [[line for line in copy if line.startswith((EARLY, "coexist handoff "))] for copy in copies]
    steps = rows[1] or rows[0]
    phases = [line.split()[-1] for line in steps if line.startswith(EARLY + "start ")
              and line.split()[-1] in HANDOFF_PHASES]
    rc = [int(m[1]) for line in steps if (m := re.fullmatch(HANDOFF_RC + r"([0-9]{1,3})", line))]
    verified = (rows[0] == rows[1] and len(steps) == len(HANDOFF_ORDER) and
                all(re.fullmatch(rule, line) for rule, line in zip(HANDOFF_ORDER, steps)))
    timeout = any(line.startswith(EARLY + "TIMEOUT ") or line == HANDOFF_RC + "124"
                  for copy in rows for line in copy)
    card = re.fullmatch(HANDOFF_ORDER[-2], steps[-2])[1] if verified else None
    return dict(sequence_verified=verified, card=card, last_phase=phases[-1] if phases else None,
                returned=rc[0] if len(rc) == 1 else None, timeout=timeout)


def coexist(pre, dmesg, checks, counts, atomic, early):
    """Match two complete copies of a single invocation. Never splice partial phases."""
    data = {}
    sources = (pre, dmesg)
    # Strip only the envelope used by mark() and printk. Do not export raw lines.
    rd_mark = "starting kmstest RD_PTR|" if early else ""
    pattern = (r"(?:^== [0-9.]+ |HOUJI-SDE: )((?:" + rd_mark + r"display test START|upstream display driver released|"
               r"insmod returned |coexist |KMS events PASSED).*)|"
               r"(HOUJI-SDE-EARLY:.*|KMS-TEST: (?:/dev/dri/card\d+ is msm_drm|COEXIST |\d+ flips |marker row |"
               r"event|DRM sequence |DRM intervals |XR24 pitch=|SETCRTC returned|PASSED:|"
               r"ATOMIC|PRIME |(?:\d+ )?DMABUF ).*|KGSL-TEST: .*)")
    copies = [[a or b for a, b in re.findall(pattern, s, re.M)] for s in sources]
    handover = [RELEASED, "insmod returned 0"]
    card = CARD.pattern
    if early:
        handover = [*HANDOFF_ORDER, RD_MARK]
        handoff = data["handoff"] = early_handoff(copies)
        if not handoff["sequence_verified"]:
            checks.append("incomplete_early_handoff")
        if not any("coexist KMS start" in s or "KMS-TEST: " in s for s in sources):
            return data, False, any(s.count(START) > 1 or s.count(HANDOFF_START) > 1 for s in sources)
        if handoff["card"]:
            card = "KMS-TEST: /dev/dri/" + handoff["card"] + " is msm_drm"
            if any([m[0] for m in CARD.finditer(s)] != [card] for s in sources):
                checks.append("early_card_mismatch")
        # A handoff report can never be downgraded to pre-atomic KMS.
        atomic = True
    phase = [FLIPS.pattern, r"KMS-TEST: marker row .*", r"KMS-TEST: DRM sequence .*",
             r"KMS-TEST: DRM intervals .*"]
    if has_event_stats(*sources):
        phase.insert(2, EVENT.pattern)
    prime = atomic or any("coexist KMS start PRIME" in s or "KMS-TEST: PRIME " in s
                          or "KMS-TEST: DMABUF " in s for s in sources)
    buffers = []
    drawing = []
    pitch = r"\d+,\d+"
    if prime:
        pitch = "4800,4800"
        sequence = [r"KMS-TEST: \d+ DMABUF " + op for op in
                    ("allocate", "import PRIME", "add linear framebuffer")]
        buffers = ["KMS-TEST: DMABUF CPU writes to qcom,system, linear XR24 1200x2670 pitch=4800 bytes=12816384",
                   *sequence, *sequence, "KMS-TEST: PRIME two qcom,system framebuffers ready"]
        drawing = [re.escape("KMS-TEST: DMABUF CPU writes and DRM events only. No GPU rendering. Check the panel by eye.")]
        if not has_event_stats(*sources):
            checks.append("missing_prime_event_counters")
    start = "coexist KMS start PRIME" if prime else "coexist KMS start"
    modeset = [r"KMS-TEST: SETCRTC returned, .+"]
    forward, reverse = phase.copy(), phase.copy()
    if atomic:
        start = ATOMIC_START
        modeset = ["KMS-TEST: ATOMIC TEST_ONLY ok primary XR24 full frame",
                   "KMS-TEST: ATOMIC modeset complete, nonblocking flips with OUT_FENCE_PTR"]
        # kmstest keeps both counters over the pause. The second line is cumulative.
        for steps, n in ((forward, 240), (reverse, 480)):
            steps.append(f"KMS-TEST: ATOMIC verified commits={n} sync_files={n} matching_events={n}")
    order = [
        START + r" .+", *handover,
        start, card, *buffers,
        "KMS-TEST: XR24 pitch=" + pitch + " bars: .+", *modeset,
        COEXIST + "FORWARD", *forward, COEXIST + "READY", "coexist forward complete",
        r"coexist loading msm_kgsl\.ko", "coexist insmod returned 0", OPEN,
        "KGSL-TEST: opening the device starts the GPU", "KGSL-TEST: 1 open device: ok",
        "KGSL-TEST: 2 read properties: ok",
        r"KGSL-TEST: chip 0x43051401, gpu id \d{1,10}, gmem \d{1,10} KB, mmu [1-9]\d{0,9}",
        "KGSL-TEST: close device: ok", "coexist open returned 0", POWER + r"1 [1-9]\d{0,8} 0",
        COEXIST + "REVERSE", *reverse, *drawing, COEXIST + "PASSED", "coexist reverse complete", COMBINED,
    ]
    duplicate = (any(s.count(START) > 1 or s.count(OPEN) > 1 or len(FLIPS.findall(s)) > 2 or
                     "KMS-TEST: PASSED:" in s or any(s.count(COEXIST + m) > 1 for m in ("READY", "PASSED"))
                     for s in sources) or (len(copies[0]) == len(copies[1]) == len(order) and copies[0] != copies[1]))
    complete = (copies[0] == copies[1] and len(copies[0]) == len(order) and
                all(re.fullmatch(rule, line) for rule, line in zip(order, copies[0])))
    if not complete:
        checks.append("incomplete_coexist_sequence")
    if prime:
        data["prime"] = dict(sequence_verified=complete, gpu_rendering="unverified")
    if atomic:
        data["atomic"] = dict(sequence_verified=complete)

    previous = previous_end = None
    for label, stop, y in (("forward", "READY", 2570), ("reverse", "PASSED", 60)):
        parts = [s.partition(COEXIST + label.upper())[2].partition(COEXIST + stop)[0] for s in sources]
        flips = FLIPS.search(parts[0])
        moved = int(flips[3]) if flips else None
        timing, problem = cadence(*parts, moved)
        if not timing or problem:
            checks.append(label + "_" + (problem or "missing_cadence"))
        if not valid_flips(flips) or f" final_y={y} height=24\n" not in parts[0]:
            checks.append(label + "_invalid_round")
        span = re.search(r"DRM sequence first=(\d{1,10}) last=(\d{1,10}) ", parts[0])
        if span:
            if previous is not None and not 0 < (int(span[1]) - previous) % 2**32 < 2**31:
                checks.append("coexist_sequence_discontinuity")
            previous = int(span[2])
        if timing and (stats := timing.get("event_counters")):
            if previous_end is not None and (stats["start"] - previous_end) % 2**32 >= 2**31:
                checks.append("coexist_counter_discontinuity")
            previous_end = stats["end"]
        data[label] = dict(flips=int(flips[1]) if flips else None, vblank_delta=moved, cadence=timing)

    # Power-off can precede or follow the close() message. Count all kernel
    # results after this open, not stale results or the shell's own summary.
    after = dmesg.partition("HOUJI-SDE: " + OPEN + "\n")[2]
    window, _, tail = after.partition("HOUJI-SDE: " + POWER)
    boot = re.findall(r"KGSL-STEP: gen7_hwsched_first_boot:\d+ gen7_hwsched_gpu_boot$", window, re.M)
    started = (len(boot) == 1 and 0 <= window.find("KGSL-TEST: opening the device") <
               window.find(boot[0]) < window.find("KGSL-TEST: 1 open device: ok"))
    powers = re.findall(r"KGSL-STEP: GPU power off returned (.*)$", after, re.M)
    failed = sum(rc != "0" for rc in powers)
    data["kgsl"] = dict(boot=started, power_off_count=len(powers), power_off_failures=failed)
    if not started:
        checks.append("kgsl_boot_unconfirmed")
    if (not powers or not tail.startswith(f"1 {len(powers)} 0\n") or "GPU power off returned " in tail or
            (started and window.find("KGSL-STEP: GPU power off returned ") < window.find(boot[0]))):
        checks.append("kgsl_power_mismatch")
    if failed:
        counts["kgsl_power_off"] = failed
    if "KGSL-STEP: fault reported by " in after:
        counts["kgsl_fault"] = after.count("KGSL-STEP: fault reported by ")
    return data, complete, duplicate


RD_MARK = "starting kmstest RD_PTR v1"
RD_SAMPLE = re.compile(r"HOUJI-RD: enc=(\d{1,10}) n=(\d{1,10}) base=(\d{1,10}) wr=(\d{1,10}) "
                       r"end=(\d{1,10}) us=(\d{1,10}) waits=(\d{1,10}) max_us=(\d{1,10}) "
                       r"timeouts=(\d{1,10})$", re.M)


def read_pointer(dmesg, checks, counts, combined):
    """Only count this invocation. The WR field is sampled after the wait returns."""
    start = "HOUJI-SDE: " + RD_MARK + "\n"
    # With a lost marker, still report any timeout. The unique start check
    # below prevents accepting those samples as a complete invocation.
    section = dmesg.split(start, 1)[-1]
    samples = [tuple(map(int, match.groups())) for match in RD_SAMPLE.finditer(section)]
    if re.search(r"HOUJI-RD: (?:timeout|enc=.* timeouts=0*[1-9])", section):
        counts["read_pointer_timeout"] = 1
    expected = [1, 2, 3, 4, *range(60, 481 if combined else 241, 60)]
    if combined:
        for phase, stop, wanted in (("FORWARD", "READY", expected[:8]),
                                    ("REVERSE", "PASSED", expected[8:])):
            part = section.partition(COEXIST + phase)[2].partition(COEXIST + stop)[0]
            if [int(m[2]) for m in RD_SAMPLE.finditer(part)] != wanted:
                checks.append("read_pointer_" + phase.lower() + "_incomplete")
    if (dmesg.count(start) != 1 or section.count("HOUJI-RD: enc=") != len(samples)
            or [row[1] for row in samples] != expected
            or len({row[0] for row in samples}) != 1):
        checks.append("missing_read_pointer_samples")
        return None
    last_n = last_waits = last_max = 0
    last_end = None
    for enc, n, base, wr, end, us, waits, max_us, timeouts in samples:
        delta, span = waits - last_waits, n - last_n
        # kmstest submits one flip at a time. Each intervening flip must
        # advance the same u32 counter before this flip takes its snapshot.
        progress = (last_end is None or
                    span - 1 <= (base - last_end) % 2**32 < (end - last_end) % 2**32 < 2**31)
        if (max(enc, base, wr, end, us, max_us) >= 2**32 or not 0 <= delta <= span
                or max_us < max(last_max, us) or (not waits and max_us)
                or (wr == base and not delta) or (wr != base and (delta == span or us or end != wr))
                or not progress or not 0 < (end - base) % 2**32 < 2**31):
            checks.append("inconsistent_read_pointer_samples")
            return None
        last_n, last_waits, last_max, last_end = n, waits, max_us, end
    return dict(samples=len(samples), events=n, waits=waits, max_us=max_us, timeouts=timeouts)


def touch_summary(pre):
    """Summarize the kernel counters independently of KMS and human confirmation."""
    keys = ("irq c0 c0_1564 native_11 other message_errors parse_errors empty inactive "
            "active multi pressed released forced").split()
    stages = ("idle", "single", "double")
    lines = [line for line in pre.splitlines() if line.startswith("TOUCH-TEST:")]
    if lines == ["TOUCH-TEST: unavailable"]:
        return {"status": "unavailable"}
    invalid = {"status": "incomplete"}
    if len(lines) != len(stages):
        return invalid
    windows = {}
    for stage, line in zip(stages, lines):
        match = re.fullmatch("TOUCH-TEST: " + stage + "".join(" " + k + r"=([0-9]{1,10})"
                                                               for k in keys), line)
        if not match:
            return invalid
        v = dict(zip(keys, map(int, match.groups())))
        if (max(v.values()) > 0xffffffff or v["c0_1564"] > v["c0"] or v["multi"] > v["active"]
                or v["irq"] != v["c0"] + v["native_11"] + v["other"] + v["message_errors"]
                or v["native_11"] != v["parse_errors"] + v["empty"] + v["inactive"] + v["active"]
                or v["pressed"] != v["released"] + v["forced"]
                or v["pressed"] > v["active"] + 15 * v["multi"]
                or (v["active"] and v["pressed"] < (2 if v["multi"] else 1))
                or (v["active"] and not (v["forced"] or v["empty"] or v["inactive"]))
                or v["released"] > 16 * (v["native_11"] - v["parse_errors"])
                or v["forced"] > 16 * (v["message_errors"] + v["parse_errors"])):
            return invalid
        windows[stage] = v
    idle, single, double = windows.values()
    if any(v["message_errors"] or v["parse_errors"] or v["forced"] for v in windows.values()):
        status = "driver_errors"
    elif idle["active"]:
        status = "activity_during_idle"
    elif (single["active"] and not single["multi"] and single["pressed"] >= 1
          and double["multi"] and double["pressed"] >= 2):
        status = "native_transitions_seen"
    elif all(v["c0"] and not v["native_11"] for v in (single, double)):
        status = "raw_without_native"
    elif any(not v["irq"] for v in (single, double)):
        status = "no_irq_in_window"
    else:
        status = "inconclusive"
    return dict(status=status, windows=windows, user_actions="unverified", evdev="unverified")


# Match complete record labels. Deduplicate even malformed, indented copies
# and copies after printk prefixes. Do not mistake THERMAL_SENSOR: or
# VOLTAGE_LEVEL: diagnostics for pieces of a second trial.
SENSOR_RECORD = re.compile(
    r"^[ \t]*(?:<[0-9]+>[ \t]*)?(?:\[[^\]\r\n]{1,40}\][ \t]*){0,3}"
    r"(SENSOR|QP|QL|QT|PAIR|LEVEL|TOUCH-TEST):", re.M)


def touch_preflight(pre, dmesg):
    # Coexist writes one block just before the display handover. Keep this
    # evidence even if that handover fails, but never join different reports.
    rows = pre.splitlines()
    marker = "TOUCH-TEST: coexist preflight v1"
    starts = [i for i, row in enumerate(rows) if START in row]
    if (rows.count(marker) != 1 or len(starts) != 1 or "=== dmesg" in dmesg
            or "TOUCH-TEST" in SENSOR_RECORD.findall(dmesg) or dmesg.count(START) > 1
            or not re.fullmatch(r"== \d+\.\d\d display test START \S+", rows[starts[0]])):
        return {"status": "incomplete"}
    first, end = rows.index(marker), starts[0]
    if (end - first not in (2, 4) or SENSOR_RECORD.findall(pre).count("TOUCH-TEST") != end - first
            or not all(row.startswith("TOUCH-TEST: ") for row in rows[first+1:end])):
        return {"status": "incomplete"}
    return touch_summary("\n".join(rows[first+1:end]))


def sparse_change(table, field):
    def rate(k):
        return table[k][field] / table[k]["frames"]

    return min(rate("single"), rate("double")) >= max(rate("idle"), rate("rest1"), rate("rest2")) + 0.01


def touch_levels(pre, touch, dmesg=""):
    """Accept aggregate evidence only for the matching three prompted windows."""
    invalid = {"status": "incomplete"}
    if not touch or touch["status"] not in ("raw_without_native", "unavailable"):
        return invalid
    rows = pre.splitlines()
    positions = [i for i, line in enumerate(rows) if line.startswith("LEVEL:")]
    marker = "TOUCH-TEST: coexist preflight v1"
    if (rows.count(marker) != 1 or "LEVEL" in SENSOR_RECORD.findall(dmesg)
            or SENSOR_RECORD.findall(pre).count("LEVEL") != len(positions)):
        return invalid
    stop = rows.index(marker)
    if positions == [stop-1] and rows[stop-1] == "LEVEL: unavailable":
        return {"status": "unavailable"}
    if positions != list(range(stop-6, stop)) or "windows" not in touch:
        return invalid
    windows = touch["windows"]
    if any(not 0 < v["irq"] == v["c0"] == v["c0_1564"] for v in windows.values()):
        return invalid

    def fields(line, label, names):
        keys = names.split()
        m = re.fullmatch("LEVEL: " + label + "".join(" " + k + r"=([0-9]{1,5})" for k in keys), line)
        if m:
            return dict(zip(keys, map(int, m.groups())))
        return None

    head = fields(rows[stop-6], "v1", "read valid shape checksum gaps timing train")
    if not head or head["read"] != head["valid"] + head["shape"] + head["checksum"]:
        return invalid
    if head["shape"] or head["checksum"] or head["gaps"] or head["timing"]:
        return {"status": "stream_unverified", "totals": head}
    if (not 180 <= head["train"] <= 300 or head["read"] > 5000 or
            abs(head["read"] - sum(v["irq"] for v in windows.values())) > 8):
        return invalid
    table = {}
    phases = ("idle", "single", "rest1", "double", "rest2")
    for i, (k, tenths) in enumerate(zip(phases, (20, 60, 15, 60, 15))):
        w = fields(rows[stop-5+i], k, "frames pos neg broad common peak")
        if not w or not 9 * tenths <= w["frames"] <= 15 * tenths or w["peak"] > 15:
            return invalid
        if (max(w["pos"], w["neg"]) + w["broad"] > w["frames"] or
                w["common"] > w["frames"] or ((w["pos"] or w["neg"]) and w["peak"] < 2) or
                (w["broad"] and w["peak"] < 1)):
            return invalid
        table[k] = w
    if abs(table["idle"]["frames"] + head["train"] - windows["idle"]["irq"]) > 8:
        return invalid
    for key, rest in (("single", "rest1"), ("double", "rest2")):
        margin = windows[key]["irq"] - table[key]["frames"] - table[rest]["frames"]
        if not 40 <= margin <= 80:
            return invalid

    def rate(k, field):
        return table[k][field] / table[k]["frames"]

    controls = ("idle", "rest1", "rest2")
    if any(rate(k, field) > 0.01 for k in phases for field in ("broad", "common")):
        verdict = "broad_or_common_change"
    elif any(rate(k, field) > 0.005 for k in controls for field in ("pos", "neg")):
        verdict = "unstable_rest"
    elif any(sparse_change(table, field) for field in ("pos", "neg")):
        verdict = "sparse_change_in_both_windows"
    else:
        verdict = "inconclusive"
    return dict(status=verdict, totals=head, windows=table, layout="hypothesis",
                contacts="unverified")


def touch_comparison(pre, dmesg, levels):
    """Two consecutive trials with independent calibration and the same cues."""
    invalid = {"status": "incomplete"}
    marker = "SENSOR: watch then press v1"
    rows = pre.splitlines()
    tags = ("SENSOR:", "QP:", "QL:", "QT:", "PAIR:", "LEVEL:", "TOUCH-TEST:")
    starts = [i for i, row in enumerate(rows) if START in row]
    if (len(starts) != 1 or rows.count(marker) != 1 or not levels or
            SENSOR_RECORD.search(dmesg) or len(SENSOR_RECORD.findall(pre)) != 25):
        return invalid
    a, b = rows.index(marker), starts[0]
    if ([i for i, line in enumerate(rows) if line.startswith(tags)] != list(range(a, b))
            or b-a != 25):
        return invalid
    quiet = rows[a+1:a+13]
    active = rows[a+13:b]
    if ([x.partition(":")[0] for x in quiet] != ["QP"]*2 + ["QL"]*6 + ["QT"]*4 or
            [x.partition(":")[0] for x in active] != ["PAIR"]*2 + ["LEVEL"]*6 + ["TOUCH-TEST"]*4):
        return invalid
    renamed = {"QL": "LEVEL", "QT": "TOUCH-TEST"}
    ctrl = "\n".join(renamed[line.split(":")[0]] + line[2:] for line in quiet[2:]) + "\n" + rows[b]
    counts = touch_preflight(ctrl, dmesg)
    control = touch_levels(ctrl, counts)
    if any("windows" not in trial for trial in (control, levels)):
        return invalid

    parsed = {}
    for label, tag, data in (("watch", "QP", quiet), ("press", "PAIR", active)):
        result = {}
        for idx, name in enumerate(("single", "double")):
            keys = ("pre", "on", "off", "tail", "pair", "common")
            pattern = tag + ": " + name + "".join(" " + k + r"=([0-9]|1[0-5])" for k in keys)
            match = re.fullmatch(pattern, data[idx])
            if not match:
                return invalid
            group = dict(zip(keys, map(int, match.groups())))
            on, off = group["on"], group["off"]
            if (max(group["pair"], group["common"]) > 4 or
                    any(group[k] in (8, 12) for k in keys[:4]) or
                    bool(group["pair"]) != bool(on & 3) or
                    (group["pair"] >= 3 and not ((on & 1 and off & 2) or (on & 2 and off & 1)))):
                return invalid
            result[name] = group
        parsed[label] = result
    # Keep the B32 broad/rest verdict even when some groups look reversible.
    status = "inconclusive"
    limits = []
    # Opposite signs may cancel in the phase mean and evade the same-sign
    # count. The second-largest response is reported in power-of-two bins.
    # Bin 2 spans [4,8) so even this bin can hide multiple 6-sigma outliers.
    if any(w["peak"] >= 2 for w in control["windows"].values()):
        limits.append("control_peak")
    if any(levels["windows"][k]["peak"] >= 2 for k in ("idle", "rest1", "rest2")):
        limits.append("rest_peak")
    if (control["status"] != "inconclusive" or
            any(any(v.values()) for v in parsed["watch"].values()) or
            any(max(w[f] for f in ("pos", "neg", "broad", "common")) > w["frames"] * 0.005
                for w in control["windows"].values())):
        status = "control_not_quiet"
    elif levels["status"] in ("unstable_rest", "broad_or_common_change"):
        status = "distributed_or_persistent_change"
    elif (levels["status"] == "sparse_change_in_both_windows" and
          not any(v["broad"] or v["common"] for v in levels["windows"].values()) and
          parsed["press"]["single"]["on"] == parsed["press"]["double"]["on"] and
          all(g["pair"] == 4 and not (g["pre"] or g["tail"] or g["common"])
              and (g["on"], g["off"]) in ((1, 2), (2, 1)) for g in parsed["press"].values())):
        # PAIR compares against the immediate pre-hold mean while LEVEL
        # compares individual frames against the initial baseline. In case
        # of disagreement, keep both observations but do not infer recovery.
        direction = "neg" if parsed["press"]["single"]["on"] == 1 else "pos"
        if not sparse_change(levels["windows"], direction):
            limits.append("direction_conflict")
        elif any(2 * levels["windows"][k][direction] < levels["windows"][k]["frames"]
                 for k in ("single", "double")):
            # Two short pulses can move both means. Require same-sign
            # evidence in at least half the frames of each six-second cue.
            limits.append("short_response")
        if not limits:
            status = "reversible_change_in_both_windows"
    return dict(status=status, control=control, groups=parsed, contacts="unverified", limits=limits)


def private_pass(pre, dmesg, info, rd):
    """Require the same one-client trial in both logs, plus the two report-only samples."""
    incomplete = {"status": "incomplete"}
    handoff = info.get("handoff") or {}
    if (not handoff.get("sequence_verified") or not info.get("atomic", {}).get("sequence_verified") or
            not rd or rd["events"] != 480 or rd["timeouts"] or "HOUJI-CMD:" in dmesg):
        return incomplete
    # The two independent log streams must agree on ordering and duration.
    pattern = (r"(?:^== [0-9.]+ |HOUJI-SDE: )(private .*|coexist KMS start .*|coexist reverse complete)|"
               r"(KMS-TEST: (?:PRIVATE .*|ATOMIC verified commits=480 .*|COEXIST PASSED))")
    states = [[a or b for a, b in re.findall(pattern, src, re.M)] for src in (pre, dmesg)]
    if states[0] != states[1] or len(states[0]) != 10:
        return incomplete
    verified = states[0][6]
    match = re.fullmatch(r"KMS-TEST: PRIVATE verified commits=240 pairs=240 elapsed_us=([1-9][0-9]{0,6})", verified)
    if not match or states[0] != [
            ATOMIC_START, "private trial v1",
            "KMS-TEST: ATOMIC verified commits=480 sync_files=480 matching_events=480",
            "KMS-TEST: PRIVATE READY", "private baseline ready", "KMS-TEST: PRIVATE BEGIN release retire",
            verified, "KMS-TEST: COEXIST PASSED", "private endpoints recorded", "coexist reverse complete"]:
        return incomplete
    rows = pre.partition("KMS-TEST: COEXIST PASSED\n")[2].partition("private endpoints recorded")[0]
    lines = rows.splitlines()
    if (pre.count("HOUJI-CMD:") != 2 or len(lines) != 3 or
            not re.fullmatch(r"== [0-9.]+ ", lines[-1])):
        return incomplete
    helper = Path(__file__).resolve().parent.parent / "native/check-progress.py"
    if not helper.is_file():
        return incomplete
    result = runpy.run_path(str(helper))["analyze"]("\n".join(lines[:2]))
    if result["status"] != "matching_progress_with_irqs":
        return result
    route = result["route"]
    encoders = {int(m[1]) for m in RD_SAMPLE.finditer(dmesg.split("HOUJI-SDE: " + RD_MARK + "\n")[-1])}
    if handoff["card"] != f"card{route['card']}" or encoders != {route["enc"]}:
        return {"status": "route_changed"}
    elapsed = int(match[1])
    result["elapsed_us"] = elapsed
    # The trial alternates FB objects after 480 ordinary atomic updates.
    # No frame can complete faster than a sustained 130 Hz on this panel.
    if result["delta"]["start"] != 240 or result["delta"]["changed"] != 240:
        result["status"] = "unexpected_frame_count"
    elif not 1800000 <= elapsed <= min(8000000, result["elapsed_ms"] * 1000 + 10000):
        result["status"] = "invalid_duration"
    else:
        result["status"] = "matching_private_pairs_with_irqs"
    return result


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

    early = "HOUJI-SDE-EARLY:" in log or "coexist handoff " in log
    combined = early or COEXIST in log or "coexist KMS start" in log or OPEN in log or COMBINED in log
    extra = {}
    sensor_tags = set(SENSOR_RECORD.findall(pre))
    if "TOUCH-TEST" in sensor_tags:
        extra["touch"] = touch_preflight(pre, dmesg)
    if "LEVEL" in sensor_tags:
        extra["touch_levels"] = touch_levels(pre, extra.get("touch"), dmesg)
    if sensor_tags - {"LEVEL", "TOUCH-TEST"}:
        extra["touch_comparison"] = touch_comparison(pre, dmesg, extra.get("touch_levels"))
    atomic = combined and (ATOMIC_START in log or "KMS-TEST: ATOMIC" in log)
    if atomic or RD_MARK in log or "HOUJI-RD:" in log:
        extra["read_pointer"] = read_pointer(dmesg, checks, counts, combined)
    if combined:
        info, finished, duplicate = coexist(pre, dmesg, checks, counts, atomic, early)
        extra["coexist"] = info
        if any(tag in log for tag in ("private trial", "KMS-TEST: PRIVATE", "HOUJI-CMD:", "private baseline")):
            info["private_fences"] = private_pass(pre, dmesg, info, extra.get("read_pointer"))
            if info["private_fences"]["status"] != "matching_private_pairs_with_irqs":
                checks.append("private_fences_unverified")
        flips = timing = None  # Each phase has its own counter and cadence.
    else:
        flips = FLIPS.search(dmesg) or FLIPS.search(pre)
        timing, problem = cadence(pre, dmesg, int(flips[3]) if flips else None)
        if problem:
            checks.append(problem)
        duplicate = (any(s.count(START) > 1 or len(FLIPS.findall(s)) > 1
                         for s in (pre, dmesg)) or len(set(FLIPS.findall(log))) > 1)
        finished = complete(pre) or complete(dmesg)
    flip_fail = re.search(r"KMS-TEST: flip (\d{1,9}) FAILED", log)
    has_sde = bool(CARD.search(log))
    if counts.get("panic_or_oops"):
        result = "crash"
    elif duplicate or "=== dmesg" in dmesg:
        result = "multiple_or_conflicting_reports"
    elif counts.get("reset_gpio"):
        result = "upstream_panel_reset"
    elif START not in log:
        result = "no_test_start"
    elif early and info["handoff"]["timeout"]:
        result = "handoff_timeout"
    elif (early and not info["handoff"]["sequence_verified"]) or (not early and RELEASED not in log):
        result = "handoff_incomplete"
    elif LINK_ERRORS.intersection(counts):
        result = "command_or_link_error"
    elif not has_sde:
        result = "vendor_card_unconfirmed"
    elif counts or "display test FAILED" in log or re.search(r"KMS-TEST: [^\n]*FAILED|\bHANGS\b", log):
        result = "output_error"
    elif combined and re.search(r"(?:KGSL-TEST:|COEXIST |coexist |KMS-TEST: ATOMIC )[^\n]*(?:FAILED|TIMEOUT)", log):
        result = "output_error"
    elif not finished:
        result = "insufficient_evidence"
    elif combined:
        result = "coexist_with_unresolved_checks" if checks or warnings else "coexist_events_only"
    elif checks or warnings:
        result = "kms_events_with_unresolved_checks"
    else:
        result = "kms_events_only"
    return dict(stage=result, visual="unverified", warnings=dict(warnings), errors=counts,
                vendor_card=has_sde, first_failed_flip=int(flip_fail[1]) if flip_fail else None,
                flips=int(flips[1]) if flips else None, vblank_delta=int(flips[3]) if flips else None,
                trace=trace, trace_checks=checks, cadence=timing, **extra)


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
            if START not in log and expected != PASSED:
                expected = next((msg for msg in PREFLIGHT if msg in log), expected)
            last = re.findall(r"^ *last result: ([^\n]+)", text, re.M)
            valid = valid and expected in log and len(last) == 1 and last[0].startswith(expected)
            if expected == PASSED:
                valid = valid and "screen: a display device exists" in text and "limited report" not in text
                if COMBINED in log or COMBINED in text:
                    valid = valid and COMBINED in log and last == [COMBINED]
            elif expected in PREFLIGHT:
                valid = valid and last == [expected] and sum(log.count(msg) for msg in PREFLIGHT) == 1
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
    if "touch" in s and (not valid or state != ["done"]):
        s["touch"] = {"status": "incomplete"}
        if "touch_levels" in s:
            s["touch_levels"] = {"status": "incomplete"}
        if "touch_comparison" in s:
            s["touch_comparison"] = {"status": "incomplete"}
    s.update(states=state, state_valid=valid, previous_stages=sorted({k for k, _ in previous}),
             previous_panic=any(v for _, v in previous),
             readonly_disks=int(protection[0][0]) if len(protection) == 1 else None,
             rejected=int(protection[0][1]) if len(protection) == 1 else None)
    if not log.strip():
        s["stage"] = "report_unavailable"
    elif s["stage"] in ("kms_events_only", "coexist_events_only") and (
            state != ["done"] or not valid or "=== dmesg" not in log or
            s["readonly_disks"] != 6 or s["rejected"] != 0):
        s["stage"] = ("coexist_with_unresolved_checks" if "coexist" in s
                      else "kms_events_with_unresolved_checks")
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
