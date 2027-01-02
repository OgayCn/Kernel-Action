#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Observe synthetic registration, progress and optional input status in RAM."""
from pathlib import Path
import re
import runpy

HERE = Path(__file__).resolve().parent
sample = runpy.run_path(str(HERE / "test-sample-progress.py"))
common = sample["common"]
soc = "sys/firmware/devicetree/base/soc"
drivers = "sys/bus/platform/drivers"
gpu = "sys/class/kgsl/kgsl-3d0"
heap = "sys/class/dma_heap/qcom,system"
card, panel, cmd, irq, times = [sample[k] for k in ("CARD", "PANEL", "CMD", "IRQ", "TIMES")]
default = dict(drm="registered", panel="connected", enabled="enabled", gpu="registered",
               gmu="bound", heap="registered", counters="unknown")
all_unknown = dict.fromkeys(default, "unknown")
no_display = dict(drm="unknown", panel="unknown", enabled="unknown")
cases = {
    "empty": all_unknown, "no_debugfs": {}, "no_helper": {}, "malformed": {},
    "wrong_card": no_display, "multiple": no_display, "wrong_class": no_display,
    "wrong_minor": dict(drm="unknown"), "drm_unavailable": dict(drm="unknown"),
    "disconnected": dict(panel="disconnected"), "disabled": dict(enabled="disabled"),
    "no_status": dict(panel="unknown"), "bad_status": dict(panel="unknown"),
    "bad_enabled": dict(enabled="unknown"), "wrong_gpu": dict(gpu="unknown"),
    "wrong_driver": dict(gpu="unknown"), "bad_gpu": dict(gpu="unknown"),
    "bad_gmu": dict(gmu="unknown"), "no_gmu": dict(gmu="unknown"),
    "bad_heap": dict(heap="unknown"), "heap_extra": dict(heap="unknown"),
    "heap_block": dict(heap="unknown"), "no_heap": dict(heap="unknown"),
    "rm_misc": {}, "rm_aux": {}, "rm_bound": {}, "rm_parent": {}, "rm_wrong_bus": {},
    "rm_driver": {}, "rm_major": {}, "rm_minor": {}, "rm_extra": {}, "rm_pipe": {}, "rm_legacy": {},
    "svc_dt": {}, "svc_complete": {}, "svc_wrong_driver": {}, "svc_wrong_bus": {},
    "svc_wrong_dt": {}, "svc_duplicate": {}, "svc_class": {}, "svc_pipe": {},
    "svc_extra": {}, "svc_zero": {}, "svc_wrong_class": {},
    "normal": dict(counters="matching"),
    "card0": dict(counters="matching"), "extended": dict(counters="matching"),
    "wrapped": dict(counters="matching"),
    "no_kgsl": dict(gpu="unknown", gmu="unknown", counters="matching"),
    "steady": dict(counters="quiet"),
    "one": {}, "pending": {}, "untracked": {}, "too_many": {},
    "mismatch": dict(counters="different"),
    "error": dict(counters="exception"), "reset": dict(counters="exception"),
    "stalled": {},
}
active = set(list(cases)[list(cases).index("normal"):])


def fixture(name, n):
    if name == "empty":
        return {"sys/empty": None}
    data = {**sample["BASE"], gpu + "/dev": "253:0\n", heap + "/dev": "248:2\n",
            gpu + "/device": None, drivers + "/kgsl-3d": None,
            soc + "/qcom,kgsl-3d0@3d00000": None, soc + "/qcom,gmu@3d68000": None,
            drivers + "/adreno-gen7-gmu/alias": None}
    if name == "multiple":
        data[sample["ROOT"] + "/card17/dev"] = "226:17\n"
    if name in ("no_heap", "heap_block"):
        del data[heap + "/dev"]
        data[heap] = None
    if name == "no_status":
        del data[panel + "/status"]
    if name == "drm_unavailable":
        del data[card + "/dev"]
    if name == "no_kgsl":
        del data[gpu + "/dev"]
    values = {
        "wrong_minor": (card + "/dev", "226:22\n"),
        "disconnected": (panel + "/status", "disconnected\n"),
        "disabled": (panel + "/enabled", "disabled\n"),
        "bad_enabled": (panel + "/enabled", "enabled\nNEVER_COPY\n"),
        "bad_status": (panel + "/status", "NEVER_COPY\n"),
        "bad_gpu": (gpu + "/dev", "0:0\n"),
        "bad_heap": (heap + "/dev", "246:1048576\n"),
        "heap_extra": (heap + "/dev", "246:0\nNEVER_COPY\n"),
    }
    if name in values:
        k, v = values[name]
        data[k] = v
    if name in active:
        start = 0xffffffff if name == "wrapped" else 100
        data.update(sample["state"](start))
        if name == "stalled":
            del data[cmd]
            data[cmd.rsplit("/", 1)[0]] = None
        end = sample["state"](dict(steady=100, wrapped=2, one=101, too_many=1000000).get(name, 104))
        for case, key, old, new in (
            ("pending", cmd, "wr_pending=0", "wr_pending=1"),
            ("untracked", cmd, "auto=0", "auto=1"),
            ("mismatch", irq, "idx:30 irq:104", "idx:30 irq:103"),
            ("error", times, "retire_error=0", "retire_error=1"),
            ("reset", cmd, "reset=0", "reset=1"),
        ):
            if name == case:
                assert old in end[key]
                end[key] = end[key].replace(old, new)
        data.update({"end/" + path: value for path, value in end.items()})
    return {path.replace("card12", f"card{n}").replace("/dri/12/", f"/dri/{n}/"):
            val.replace("226:12", f"226:{n}") if val else val for path, val in data.items()}


def guest(binary, _):
    init = r"""#!/bin/busybox sh
export PATH=/bin
/bin/busybox mount -t proc proc /proc || exit 1
/bin/busybox --install -s /bin
[ ! -d /sys ] || exit 1
sh /test-touch-passive.sh /touch-passive.sh || poweroff -f
for case_id in CASES; do
    cd /fixture/$case_id || break
    ln -snf "$PWD/sys" /sys || break
    exec_path=/observe.sh
    n=12
    case "$case_id" in
        card0) n=0 ;;
        extended) n=192 ;;
        wrong_card) n=128 ;;
        no_helper) exec_path=/simple/observe.sh ;;
        malformed) exec_path=/other/observe.sh ;;
    esac
    echo "BEGIN $case_id"
    case "$case_id" in
        svc_*)
            bus=$PWD/sys/bus/platform
            dt=$PWD/sys/firmware/devicetree/base
            p=$PWD/sys/devices/virtual/smcinvoke/smcinvoke
            mkdir -p "$bus/devices" "$bus/other" "$p" sys/class/smcinvoke
            if [ "$case_id" != svc_dt ]; then
                dest=$p
                [ "$case_id" != svc_wrong_class ] || dest=$bus/other
                ln -s "$dest" sys/class/smcinvoke/smcinvoke
                case "$case_id" in
                    svc_pipe) mkfifo "$p/dev" ;;
                    svc_extra) printf '223:1\nNEVER_COPY\n' > "$p/dev" ;;
                    svc_zero) echo 0:1 > "$p/dev" ;;
                    *) echo 223:1 > "$p/dev" ;;
                esac
            fi
            for d in qcom_secure_buffer mem-buf smcinvoke; do
                [ "$case_id" != svc_class ] || continue
                case "$d" in
                    qcom_secure_buffer) name=$dt/soc/qcom,secure-buffer ;;
                    mem-buf) name=$dt/soc/qcom,mem-buf ;;
                    smcinvoke) name=$dt/firmware/qcom_smcinvoke ;;
                esac
                dir=$bus/drivers/$d
                mkdir -p "$name" "$dir"
                [ "$case_id" != svc_dt ] || continue
                for id in 0 1; do
                    [ "$id" = 0 ] || [ "$case_id" = svc_duplicate ] || continue
                    dev=$PWD/sys/devices/$d.$id
                    mkdir -p "$dev"
                    ln -s "$dev" "$dir/$d.$id"
                    dest=$dir
                    [ "$case_id" != svc_wrong_driver ] || dest=$bus/other
                    ln -s "$dest" "$dev/driver"
                    dest=$name
                    [ "$case_id" != svc_wrong_dt ] || dest=$bus/other
                    ln -s "$dest" "$dev/of_node"
                    dest=$dev
                    [ "$case_id" != svc_wrong_bus ] || dest=$bus/other
                    ln -s "$dest" "$bus/devices/$d.$id"
                done
            done ;;
    esac
    case "$case_id" in
        rm_*)
            p=$PWD/sys/devices/virtual/misc/gunyah
            bus=$PWD/sys/bus/auxiliary
            node=gunyah_rsc_mgr.gh_rm_core.0
            [ "$case_id" != rm_legacy ] || node=gunyah.gh_rm_core.0
            mkdir -p "$p" "$bus/devices" sys/class/misc "$bus/drivers/example" "$bus/other"
            dest=$p
            [ "$case_id" != rm_parent ] || dest=$bus/other
            ln -s "$dest" sys/class/misc/gunyah
            case "$case_id" in
                rm_major) echo 11:1 > "$p/dev" ;;
                rm_minor) echo 10:1048576 > "$p/dev" ;;
                rm_extra) printf '10:1\nNEVER_COPY\n' > "$p/dev" ;;
                rm_pipe) mkfifo "$p/dev" ;;
                *) echo 10:127 > "$p/dev" ;;
            esac
            if [ "$case_id" != rm_misc ]; then
                dest=$p/$node
                mkdir -p "$dest"
                [ "$case_id" != rm_wrong_bus ] || dest=$bus/other
                ln -s "$dest" "$bus/devices/$node"
                if [ "$case_id" != rm_aux ]; then
                    ln -s "$bus/drivers/example" "$p/$node/driver"
                    [ "$case_id" != rm_driver ] || dest=$bus/other
                    ln -s "$dest" "$bus/drivers/example/$node"
                fi
            fi ;;
    esac
    if [ "$case_id" != empty ]; then
        mkdir -p sys/class/drm
        if [ "$case_id" != wrong_class ]; then
            ln -s "/ROOT/card$n" sys/class/drm/card$n
        fi
        gpu=/SOC/qcom,kgsl-3d0@3d00000
        gmu=/SOC/qcom,gmu@3d68000
        if [ "$case_id" != no_kgsl ]; then
            a=$gpu b=$gmu d=/DRIVERS/kgsl-3d
            case "$case_id" in
                wrong_gpu) a=$gmu ;;
                wrong_driver) d=/DRIVERS/adreno-gen7-gmu ;;
                bad_gmu) b=$gpu ;;
            esac
            ln -s "$a" GPU/device/of_node
            ln -s "$d" GPU/device/driver
            [ "$case_id" = no_gmu ] || ln -s "$b" DRIVERS/adreno-gen7-gmu/alias/of_node
        fi
        case "$case_id" in
            heap_block) mkfifo HEAP/dev ;;
            stalled) mkfifo CMD ;;
            ACTIVE)
                (sleep 1
                 for p in PATHS; do
                    p=$(echo "$p" | sed "s,/dri/12/,/dri/$n/,")
                    cat "end/$p" > "$p"
                 done) & ;;
        esac
    fi
    /bin/sh "$exec_path"
    echo "END $case_id $?"
done
echo FINISHED
poweroff -f
"""
    for k, v in [("CASES", " ".join(cases)), ("ACTIVE", "|".join(sorted(active))),
                 ("ROOT", sample["ROOT"]), ("SOC", soc), ("DRIVERS", drivers), ("GPU", gpu),
                 ("HEAP", heap), ("CMD", cmd), ("PATHS", " ".join((cmd, irq, times)))]:
        init = init.replace(k, v)
    script = (HERE / "observe.sh").read_text(encoding="utf-8")
    files = {"dev": None, "dev/null": (1, 3), "dev/console": (5, 1), "proc": None,
             "bin": None, "bin/busybox": binary, "init": init, "observe.sh": script,
             "tmp": None,
             "test-touch-passive.sh": (HERE / "test-touch-passive.sh").read_text(encoding="utf-8"),
             "touch-passive.sh": (HERE / "touch-passive.sh").read_text(encoding="utf-8"),
             "sample-progress.sh": (HERE / "sample-progress.sh").read_text(encoding="utf-8"),
             "simple": None, "simple/observe.sh": script, "other": None, "other/observe.sh": script,
             "other/sample-progress.sh": "echo NEVER_COPY\necho NEVER_COPY >&2\n"}
    for case in cases:
        n = dict(card0=0, extended=192, wrong_card=128).get(case, 12)
        for k, v in fixture(case, n).items():
            path = f"fixture/{case}/{k}"
            for m in re.finditer("/", path):
                files.setdefault(path[:m.start()], None)
            files[path] = v
    return common["archive"](files)


def verify(log):
    assert log.count("PASS: passive touch summary,") == 1, log[:650]
    assert "FINISHED" in log and not re.search(r"Kernel panic|Oops:|BUG:|WARNING:|NEVER_COPY|/sys/|/dev/", log), log[-800:]
    failures = []
    for case, changes in cases.items():
        want = dict(default, **changes)
        first = " ".join(f"{k}={v}" for k, v in want.items() if k != "counters")
        state = "unknown aux=unknown client=unknown"
        if case in ("rm_misc", "rm_wrong_bus", "rm_legacy"):
            state = "registered aux=unknown client=unknown"
        if case in ("rm_aux", "rm_driver"):
            state = "registered aux=present client=unknown"
        if case == "rm_bound":
            state = "registered aux=present client=attached"
        platform, cls = "unknown", "unknown"
        if case.startswith("svc_"):
            if case != "svc_class":
                platform = "node" if case in ("svc_dt", "svc_wrong_driver", "svc_wrong_bus",
                                              "svc_wrong_dt", "svc_duplicate") else "attached"
            if case not in ("svc_dt", "svc_pipe", "svc_extra", "svc_zero", "svc_wrong_class"):
                cls = "registered"
        line = f"buffer={platform} owner={platform} invoke={platform} invoke_class={cls}"
        expected = (f"HOUJI-OBSERVE: {first}\nHOUJI-OBSERVE: rm={state}\n"
                    f"HOUJI-OBSERVE: {line}\nHOUJI-OBSERVE: counters={want['counters']}\n")
        block = f"BEGIN {case}\n{expected}END {case} 0\n"
        if log.count(block) != 1:
            got = log.split(f"BEGIN {case}\n")[-1].split("END ")[0]
            failures.append((case, got[:300], changes))
        if case == "normal":
            print(expected, end="")
    assert not failures, failures[:8]
    print(f"PASS {len(cases)} isolated observations")


if __name__ == "__main__":
    common["run"](__doc__, guest, lambda _: None, verify)
