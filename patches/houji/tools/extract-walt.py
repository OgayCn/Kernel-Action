#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Summarize one plain-text last_kmsg locally. Never print arbitrary log text."""
import argparse
import io
import json
from pathlib import Path
import re
import sys

# Reference format: MiCode/Xiaomi_Kernel_OpenSource 317e609aa4fb
# kernel/sched/walt/walt.h WALT_BUG, walt.c walt_task_dump and walt_rq_dump.
PREFIX = re.compile(r"^\s*(?:<\d{1,3}>)?\s*(?:\[\s*(\d{1,9}\.\d{1,9})\])?"
                    r"\s*(?:\[\s*([TC]\d{1,8})\])?\s*")
ALERT = re.compile(r"WALT-BUG\s+on CPU (\d{1,3}) task (.+)")
DEMAND = re.compile(r"(ds|pds)=(\d{1,5}) is higher than (cra|pds_sum)=(\d{1,7})")
WRONG = re.compile(r".{0,16}\((\d{1,7})\) not on rq (\d{1,3})")
TASK = re.compile(r"Task:\s*.{0,16}-(\d{1,7})")
CPU = re.compile(r"task_thread_info\(p\)->cpu=(\d{1,3})")
START = re.compile(r"=*\s*WALT RQ DUMP START\s*=*")
LIMIT = 65536
MAX_EVENTS = 32


def lines(stream):
    while True:
        line = stream.readline(LIMIT + 1)
        if not line:
            return
        if len(line) > LIMIT:
            while line and not line.endswith("\n"):
                line = stream.readline(LIMIT + 1)
            yield None
        else:
            yield line.rstrip()


def parse_alert(text):
    match = ALERT.fullmatch(text)
    if not match:
        return None
    cpu, detail = match.groups()
    event = {"reporting_cpu": int(cpu), "target_pid_zero": None, "task_cpu": None}
    pair = DEMAND.fullmatch(detail)
    wrong = WRONG.fullmatch(detail)
    if pair:
        key, value, total, limit = pair.groups()
        if (key, total) not in (("ds", "cra"), ("pds", "pds_sum")):
            return None
        event.update({"kind": key, key: int(value), total: int(limit)})
    elif wrong:
        event.update(kind="wrong_rq", target_pid_zero=int(wrong[1]) == 0, rq_cpu=int(wrong[2]))
    else:
        return None
    return event


def summarize(stream):
    result = {"alerts": [], "other_or_excess_alerts": 0, "long_lines_skipped": 0,
              "rq_dump_starts": 0, "walt_bug_sites": 0, "drain_stack_seen": False}
    pending = None
    stack = 0
    stack_tag = None
    for index, line in enumerate(lines(stream)):
        if line is None:
            result["long_lines_skipped"] += 1
            pending = None
            stack = 0
            continue
        prefix = PREFIX.match(line)
        stamp, tag = prefix.groups()
        text = line[prefix.end():]
        if text.startswith("kernel BUG at ") or text.startswith("Linux version "):
            pending = None
            stack = 0
            if re.match(r"kernel BUG at kernel/sched/walt/walt\.c:\d+!", text):
                result["walt_bug_sites"] += 1
        if text == "Call trace:":
            stack = 1
            stack_tag = tag
        elif stack:
            # Look only within a single sequence of kernel stack frames.
            frame = re.match(r"(\w+)\+0x[0-9a-f]+/", text)
            if not frame or tag != stack_tag:
                stack = 0
            elif frame[1] == ("fixup_cumulative_runnable_avg", "android_rvh_dequeue_task",
                              "deactivate_task", "drain_rq_cpu_stop")[stack - 1]:
                stack += 1
                if stack == 5:
                    result["drain_stack_seen"] = True
                    stack = 0

        if text.startswith("WALT-BUG"):
            pending = None
            event = parse_alert(text)
            if event is None or len(result["alerts"]) >= MAX_EVENTS:
                result["other_or_excess_alerts"] += 1
                continue
            result["alerts"].append(event)
            pending = (index, stamp, tag)
            zero = task_cpu = None
            continue

        start = START.fullmatch(text)
        if start:
            result["rq_dump_starts"] += 1
        if not pending:
            continue
        # A per-CPU dump lists current tasks, including unrelated idle tasks.
        # Accept only a unique, bounded, same-origin preamble before START.
        first, time0, source = pending
        if (index - first > 128 or "WALT RQ DUMP END" in text or
                text.startswith(("CPU:", "Call trace:", "Kernel panic")) or
                (time0 and stamp and not 0 <= float(stamp) - float(time0) <= 2)):
            pending = None
            continue
        if start or text.startswith(("Task:", "task_thread_info(p)->cpu=")):
            if tag != source or bool(stamp) != bool(time0):
                pending = None
                continue
        if start:
            if zero is not None and task_cpu is not None:
                if event["target_pid_zero"] in (None, zero):
                    event.update(target_pid_zero=zero, task_cpu=task_cpu)
            pending = None
        elif text.startswith("Task:"):
            match = TASK.fullmatch(text)
            if not match or zero is not None:
                pending = None
            else:
                zero = int(match[1]) == 0
        elif text.startswith("task_thread_info(p)->cpu="):
            match = CPU.fullmatch(text)
            if not match or zero is None or task_cpu is not None:
                pending = None
            else:
                task_cpu = int(match[1])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("last_kmsg", type=Path)
    path = parser.parse_args().last_kmsg
    try:
        with path.open("rb") as raw:
            head = raw.read(4)
            if head.startswith((b"PK\x03\x04", b"\x1f\x8b")):
                raise ValueError()
            raw.seek(0)
            enc = "utf-16" if head.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            with io.TextIOWrapper(raw, encoding=enc, errors="replace") as stream:
                report = summarize(stream)
    except (OSError, ValueError):
        sys.exit("Cannot read input. Supply one uncompressed text log.")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
