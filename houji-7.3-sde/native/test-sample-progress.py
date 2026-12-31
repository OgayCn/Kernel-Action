#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise sample-progress.sh in a RAM-only guest using synthetic display files."""
from pathlib import Path
import re
import runpy

HERE = Path(__file__).resolve().parent
common = runpy.run_path(str(HERE / "test-handoff.py"))
analyze = runpy.run_path(str(HERE / "check-progress.py"))["analyze"]
ROOT = "sys/bus/platform/drivers/msm_drm/ae00000.qcom,mdss_mdp/drm"
CARD = ROOT + "/card12"
PANEL = CARD + "/card12-DSI-1"
DRI = "sys/kernel/debug/dri/12"
CMD = DRI + "/encoder45/cmd_progress"
IRQ = DRI + "/debug/core_irq"
TIMES = DRI + "/crtc37/cmd_timelines"
BASE = {CARD + "/dev": "226:12\n", PANEL + "/connector_id": "52\n",
        PANEL + "/enabled": "enabled\n", PANEL + "/status": "connected\n"}


def state(n):
    val = n & 0xffffffff
    s = val if val < 1 << 31 else val - (1 << 32)
    return {
        CMD: f"v=1 enc=45 connector=52 crtc=37 wr_idx=51 done_idx=30\n"
             f"route_change=0 skip=0 reset=0 empty=0 fb={val} changed={(val - 1) & 0xffffffff}\n"
             f"start={val} auto=0 wr_cb={val} done_cb={val} idle=0\n"
             f"wr_expired=0 done_expired=0 replay=0 wr_pending=0 done_pending=0 underrun=0\n",
        IRQ: f"idx:29 irq:99991 enable:1 cb:1\nidx:30 irq:{s} enable:1 cb:1\n"
             f"idx:47 irq:99992 enable:1 cb:1\nidx:51 irq:{s} enable:0 cb:0\n",
        TIMES: f"release_id=37 release_commit={val} release_done={val} release_error=0 release_reset=0\n"
               f"retire_id=52 retire_commit={val} retire_done={val} retire_error=0 retire_reset=0\n",
    }


def fixture(case):
    old, new = (0xffffffff, 2) if case == "wrap" else (100, 103)
    start = {**BASE, **state(old)}
    end = state(new)
    if case == "reset":
        end[TIMES] = end[TIMES].replace("retire_reset=0", "retire_reset=1")
    if case == "error":
        end[TIMES] = end[TIMES].replace("release_error=0", "release_error=1")
    if case == "steady":
        start[CMD] = start[CMD].replace("wr_pending=0", "wr_pending=-1")
        start[IRQ] = start[IRQ].replace("30 irq:100", "30 irq:-2147483648").replace("51 irq:100", "51 irq:301")
        start[TIMES] = ("release_id=37 release_commit=124 release_done=120 release_error=5 release_reset=6\n"
                        "retire_id=52 retire_commit=88 retire_done=87 retire_error=7 retire_reset=8\n")
    if case == "switched":
        end[CMD] = end[CMD].replace("route_change=0", "route_change=1")
    if case == "changed_idx":
        end[CMD] = end[CMD].replace("wr_idx=51", "wr_idx=47")
    if case == "second_empty":
        end[TIMES] = ""
    if case == "missing_timeline":
        del start[TIMES]
    if case == "missing":
        del start[CMD]
    if case == "multiple":
        start[DRI + "/encoder46/cmd_progress"] = start[CMD]
    if case == "two_cards":
        start[ROOT + "/card9/dev"] = "226:9\n"
    if case == "duplicate_row":
        start[CMD] += start[CMD].splitlines()[0] + "\n"
    if case == "duplicate_irq":
        start[IRQ] += start[IRQ].splitlines()[-1] + "\n"
    if case == "duplicate_retire":
        start[TIMES] += start[TIMES].splitlines()[-1] + "\n"
    if case == "no_retire":
        start[TIMES] = start[TIMES].splitlines()[0] + "\n"
    if case == "wrong_order":
        start[TIMES] = "".join(reversed(start[TIMES].splitlines(keepends=True)))
    if case == "blank_tail":
        start[TIMES] += "\n"
    changes = {
        "bad_minor": (CARD + "/dev", "226:12", "226:1"),
        "offline": (PANEL + "/status", "connected", "disconnected"),
        "off": (PANEL + "/enabled", "enabled", "disabled"),
        "foreign": (PANEL + "/connector_id", "52", "47"),
        "unknown": (CMD, "v=1", "v=2"),
        "bad_enc": (CMD, "enc=45", "enc=41"),
        "bad_name": (CMD, "changed=99", "fb=99"),
        "range": (CMD, "done_cb=100", "done_cb=4294967296"),
        "extra": (CMD, "changed=99", "changed=99 NEVER_COPY"),
        "same_idx": (CMD, "done_idx=30", "done_idx=51"),
        "negative_idx": (CMD, "wr_idx=51", "wr_idx=-1"),
        "missing_done": (IRQ, "idx:30", "idx:31"),
        "irq_range": (IRQ, "irq:100", "irq:-2147483649"),
        "wrong_type": (TIMES, "release_done=", "release_commit="),
        "wrong_retire": (TIMES, "retire_id=52", "retire_id=53"),
        "wrong_release": (TIMES, "release_id=37", "release_id=45"),
        "bad_value": (TIMES, "retire_done=100", "retire_done=NEVER_COPY"),
        "bad_reset": (TIMES, "retire_reset=0", "retire_reset=-1"),
        "bad_error": (TIMES, "release_error=0", "release_error=4294967296"),
        "bad_spaces": (TIMES, " retire_done", "  retire_done"),
        "bad_zero": (TIMES, "release_done=100", "release_done=0100"),
        "extra_value": (TIMES, "retire_reset=0", "retire_reset=0 PRIVATE"),
    }
    if case in changes:
        key, orig, replacement = changes[case]
        assert orig in start[key]
        start[key] = start[key].replace(orig, replacement)
    if case == "steady":
        return {k.replace("card12", "card0").replace("/dri/12/", "/dri/0/"):
                x.replace("226:12", "226:0") for k, x in start.items()}
    return {**start, **{"end/" + k: v for k, v in end.items()}}


CASES = {"normal": 0, "wrap": 0, "error": 0, "reset": 0, "steady": 0, "unstable": 3, "timeout": 124}
CASES.update(dict.fromkeys((
    "missing multiple two_cards duplicate_row duplicate_irq duplicate_retire bad_minor offline off "
    "foreign unknown bad_enc bad_name range extra same_idx negative_idx missing_done irq_range "
    "wrong_type wrong_retire wrong_release no_retire wrong_order bad_value switched changed_idx "
    "second_empty rebound lost_panel missing_timeline blank_tail bad_reset bad_error bad_spaces "
    "bad_zero extra_value").split(), 1))


def guest(binary, _):
    script = (HERE / "sample-progress.sh").read_text(encoding="utf-8").replace("sys=/sys", "sys=$PWD/sys")
    assert "fence_status" not in script
    init = """#!/bin/busybox sh
export PATH=/bin
/bin/busybox mount -t proc proc /proc
/bin/busybox --install -s /bin
for c in """ + " ".join(CASES) + """; do
    cd /cases/$c || break
    mkdir -p sys/class/drm
    n=12
    [ "$c" != steady ] || n=0
    ln -s "$PWD/""" + ROOT + """/card$n" "sys/class/drm/card$n"
    echo "BEGIN $c"
    case "$c" in
        normal|wrap|error|reset|switched|changed_idx|second_empty)
            (sleep 0.8
             for path in """ + " ".join((CMD, IRQ, TIMES)) + """; do
                 cat "end/$path" > "$path"
             done) & ;;
        rebound)
            (sleep 0.8
             mv """ + CMD + """ gone
             mv end/""" + CMD + " " + CMD + """) & ;;
        lost_panel)
            (sleep 0.8; echo disconnected > """ + PANEL + """/status) & ;;
        unstable|timeout)
            mv """ + IRQ + """ first
            mkfifo """ + IRQ + """ || break
            if [ "$c" = unstable ]; then
                (cat first > """ + IRQ + """
                 sleep 0.3
                 cat end/""" + IRQ + " > " + IRQ + """) &
            fi ;;
    esac
    sh /sample
    echo "END $?"
done
echo "FINISHED"
sleep 1
poweroff -f
"""
    files = {"bin": None, "dev": None, "proc": None, "dev/console": (5, 1), "dev/null": (1, 3),
             "bin/busybox": binary, "init": init, "sample": script, "cases": None}
    for case in CASES:
        for key, val in fixture(case).items():
            path = f"cases/{case}/{key}"
            for m in re.finditer("/", path):
                files.setdefault(path[:m.start()], None)
            files[path] = val
    return common["archive"](files)


def verify(log):
    assert "FINISHED" in log and not re.search("Kernel panic|Oops:|BUG:|WARNING:|NEVER_COPY|PRIVATE", log), log[-1200:]
    for case, rc in CASES.items():
        part = log.split("BEGIN " + case + "\n")[-1].split("END ")[0]
        assert "BEGIN " + case + "\n" + part + f"END {rc}\n" in log, (case, log.split("BEGIN "+case+"\n")[-1][:980])
        if rc:
            assert not part.strip(), (case, part)
            continue
        rows = part.splitlines()
        assert len(rows) == 2, (case, rows)
        card = 0 if case == "steady" else 12
        vals = {"wrap": (0xffffffff, 2), "steady": (100, 100)}.get(case, (100, 103))
        expected = ("incomplete" if case == "steady" else "completion_exception" if case in ("error", "reset")
                    else "matching_progress_with_irqs")
        assert analyze(part)["status"] == expected, (case, analyze(part))
        for i, (v, row) in enumerate(zip(vals, rows), 1):
            line, elapsed = row.rsplit(" elapsed_ms=", 1)
            assert elapsed.isdecimal() and (int(elapsed) == 0 if i == 1 else 1000 <= int(elapsed) <= 10000)
            fields = " ".join(state(v)[CMD].splitlines())
            wr = done = rcmt = rdone = tcmt = tdone = v
            rerr = rreset = terr = treset = 0
            if case == "error" and i == 2:
                rerr = 1
            if case == "reset" and i == 2:
                treset = 1
            if case == "steady":
                fields = fields.replace("wr_pending=0", "wr_pending=-1")
                wr, done, rcmt, rdone, tcmt, tdone = 301, 2147483648, 124, 120, 88, 87
                rerr, rreset, terr, treset = 5, 6, 7, 8
            assert line == (f"HOUJI-CMD: sample={i} card={card} {fields} wr_irq={wr} done_irq={done}"
                            f" release_id=37 release_commit={rcmt} release_done={rdone}"
                            f" release_error={rerr} release_reset={rreset}"
                            f" retire_id=52 retire_commit={tcmt} retire_done={tdone}"
                            f" retire_error={terr} retire_reset={treset}"), (case, row)
        if case == "normal":
            print(part, end="")
    print(f"PASS {len(CASES)} progress capture cases")


if __name__ == "__main__":
    common["run"](__doc__, guest, lambda _: None, verify)
