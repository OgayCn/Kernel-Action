#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Use BusyBox to bracket one simulated N3 private-fence pass. No real devices."""
from pathlib import Path
import re
import runpy

here = Path(__file__).resolve().parent
sample = runpy.run_path(str(here / "test-sample-progress.py"))
cmd, irq, times = (sample[x] for x in ("CMD", "IRQ", "TIMES"))
before = ["no_ready", "duplicate", "bad_series", "bad_rd", "already_started", "missing", "pending", "outstanding"]
after = ["lost", "rebound", "route", "aborted", "short", "late_pending", "partial", "fast", "lost_irq"]
pairs = {"normal": "matching_progress_with_irqs", "error": "completion_exception",
         "replay": "completion_exception", "different": "counts_differ"}
cases = before + after + list(pairs)


def fixtures(case):
    start = {**sample["BASE"], **sample["state"](100)}
    end = sample["state"](340)
    if case == "missing":
        del start[times]
    for name, items, key, old, new in (
            ("pending", start, cmd, "wr_pending=0", "wr_pending=1"),
            ("outstanding", start, times, "release_done=100", "release_done=99"),
            ("route", end, cmd, "route_change=0", "route_change=2"),
            ("late_pending", end, cmd, "done_pending=0", "done_pending=1"),
            ("partial", end, times, "retire_done=340", "retire_done=339"),
            ("lost_irq", end, irq, "idx:30", "idx:28"),
            ("error", end, times, "release_error=0", "release_error=1"),
            ("replay", end, cmd, "replay=0", "replay=1"),
            ("different", end, irq, "idx:30 irq:340", "idx:30 irq:339")):
        if case == name:
            assert old in items[key]
            items[key] = items[key].replace(old, new)
    return {**start, **{"next/" + k: v for k, v in end.items()}}


def guest(binary, _):
    script = (here / "sample-progress.sh").read_text().replace("sys=/sys", "sys=$PWD/sys")
    supervisor = (here.parent / "diag/private.sh").read_text()
    init = r"""#!/bin/busybox sh
export PATH=/bin
/bin/busybox mount -t proc proc /proc
/bin/busybox --install -s /bin
. /private.sh
G=/report H=/ handoff_card=card12 kms_pid=99999
hang() { echo "HANG $*"; }
mark() { echo "MARK $*"; }
coexist_series() { [ "$1" = 19 ] && [ "$c" != bad_series ]; }
dmesg() { echo synthetic; }
display_rd_ok() { read -r l && [ "$1" = 480 ] && [ "$c" != bad_rd ]; }
kill() {
    [ "$2" = 99999 ] || exit 70
    case "$1" in
        -0) return 0 ;;
        -USR2) echo STOP; return 0 ;;
        -USR1) echo RESUME ;;
        *) exit 71 ;;
    esac
    echo "KMS-TEST: PRIVATE BEGIN release retire" >>"$G"
    case "$c" in
        aborted) echo 'KMS-TEST: PRIVATE FAILED' >>"$G"; return 0 ;;
        normal|error|replay|different|rebound|route) sleep 2 ;;
    esac
    for p in PATHS; do cat "next/$p" >"$p"; done
    [ "$c" != lost ] || rm TIMES
    [ "$c" != rebound ] || mv next/CMD CMD
    n=240; [ "$c" != short ] || n=239
    echo "KMS-TEST: PRIVATE verified commits=240 pairs=$n elapsed_us=1992000" >>"$G"
    echo "KMS-TEST: COEXIST PASSED" >>"$G"
}
for c in CASES; do
    cd "/cases/$c" || exit 72
    mkdir -p sys/class/drm
    ln -s "$PWD/CARD" sys/class/drm/card12
    echo "BEGIN $c"
    echo "KMS-TEST: PRIVATE READY" >"$G"
    case "$c" in
        duplicate) echo "KMS-TEST: PRIVATE READY" >>"$G" ;;
        no_ready) echo "KMS-TEST: PRIVATE FAILED" >"$G" ;;
        already_started) echo "KMS-TEST: PRIVATE BEGIN release retire" >>"$G" ;;
    esac
    private_trial
    rc=$?
    grep '^HOUJI-CMD:' "$G"
    echo "END $rc"
done
echo FINISHED
sleep 1
poweroff -f
"""
    for key, val in (("PATHS", " ".join((cmd, irq, times))), ("TIMES", times), ("next/CMD CMD", f"next/{cmd} {cmd}"),
                     ("CARD", sample["CARD"]), ("CASES", " ".join(cases))):
        assert key in init
        init = init.replace(key, val)
    files = {"bin": None, "dev": None, "proc": None, "dev/console": (5, 1), "dev/null": (1, 3),
             "bin/busybox": binary, "init": init, "sample-progress.sh": script, "private.sh": supervisor,
             "cases": None}
    for case in cases:
        for key, val in fixtures(case).items():
            path = f"cases/{case}/{key}"
            for m in re.finditer("/", path):
                files.setdefault(path[:m.start()], None)
            files[path] = val
    return sample["common"]["archive"](files)


def verify(log):
    assert "FINISHED" in log and not re.search("Kernel panic|Oops:|BUG:|WARNING:|HANG |awk:|sh:", log), log[-1200:]
    for case in cases:
        start = f"BEGIN {case}\n"
        assert log.count(start) == 1
        text = log.split(start, 1)[1].split("END ", 1)[0]
        assert start + text + ("END 0\n" if case in pairs else "END 1\n") in log, (case, text)
        assert text.count("STOP\n") == int(case in before), (case, text)
        assert text.count("RESUME\n") == int(case not in before), (case, text)
        rows = [x for x in text.splitlines() if x.startswith("HOUJI-CMD: ")]
        if case in pairs:
            result = sample["analyze"]("\n".join(rows))
            assert result["status"] == pairs[case] and result["delta"]["start"] == 240, (case, text, result)
        else:
            assert not rows, (case, text)
    print(f"PASS {len(cases)} private bracket cases including failures before and after authorization")


if __name__ == "__main__":
    sample["common"]["run"](__doc__, guest, lambda _: None, verify)
