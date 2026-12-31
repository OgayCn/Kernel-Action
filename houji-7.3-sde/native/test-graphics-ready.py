#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Verify registration order on a diskless guest. No real firmware or hardware."""
from pathlib import Path
import hashlib
import re
import runpy

HERE = Path(__file__).resolve().parent
common = runpy.run_path(str(HERE / "test-handoff.py"))
DT = common["DT"]
SOC = DT + "/soc"
DRIVERS = "sys/bus/platform/drivers"
G = SOC + "/qcom,gmu@3d68000"
K = SOC + "/qcom,kgsl-3d0@3d00000"
PATH = "sys/module/firmware_class/parameters/path"
CONFIG = "proc/sys/kernel/firmware_config/"
NAMES = ("gen70900_sqe.fw", "gmu_gen70900.bin", "gen70900_zap.mbn")
PHASES = ["board", "display", "firmware", "insmod", "devices"]
GROUPS = {
    "REGISTERED": "normal late high existing alternative_name late_card late_heap late_both vendor_odm all_odm",
    "files": "no_manifest no_module",
    "KGSL present": "old_class old_kgsl old_driver old_device",
    "board": "soc_at_zero other_model bad_gpu bad_gmu bad_chip active_gpu active_gmu off_kgsl off_gmu",
    "display": "no_module_drm missing_drm old_mdss extra_card disconnected no_mode wrong_mode no_device "
               "wrong_minor both_wrong stale_device bad_major malformed_dev old_heap neighbor_heap missing_heap",
    "firmware": "missing_sqe missing_gmu missing_zap corrupt_sqe corrupt_zap bad_count duplicate "
                "wrong_order absent_path conflict missing_dir shadowed",
    "KGSL raced": "race",
    "insmod": "load_failed",
    "devices": "no_kgsl no_binding no_gmu wrong_gmu wrong_gpu wrong_driver stale_kgsl stale_minor no_kgsl_node "
               "lost_display lost_heap changed_path change_fw reindexed",
}
CASES = {name: result for result, names in GROUPS.items() for name in names.split()}
CASES.update({"timeout-" + name: "TIMEOUT " + name for name in PHASES})
EARLY = {case: state for case, state in CASES.items()
         if state != "firmware" and case not in ("existing", "change_fw", "vendor_odm", "all_odm", "no_manifest")}
EARLY.update({"no_force": "firmware", "ignored": "firmware", "unknown_force": "firmware",
              "no_ignore": "firmware", "external_path": "firmware", "absent_path": "firmware",
              "forced": "REGISTERED", "ignore_changed": "devices", "wrong_option": "arguments",
              "extra_option": "arguments"})


def tree(dtb):
    read = runpy.run_path(str(HERE.parent / "dts/n3-rgb.py"))["read"]
    data, _ = read(dtb)
    paths = {DT: ["model"], SOC + "/gpu@3d00000": ["status"], SOC + "/gmu@3d6a000": ["status"],
             K: ["compatible", "qcom,chipid"], G: ["compatible"]}
    props = {}
    for path, names in paths.items():
        node = data[path[len(DT):]]
        for name in names:
            props[path + "/" + name] = node[name]
        if "status" in node:
            props[path + "/status"] = node["status"]
    assert [x.split("  ")[1] for x in (HERE.parents[1] / "houji-7.3/gpudiag/fw.sha256")
            .read_text().splitlines()] == list(NAMES)
    return props


def fixture(case, props, early=False):
    data = {f: ("simulation " + f).encode() for f in NAMES}
    lines = [f"{hashlib.sha256(b).hexdigest()}  {f}\n" for f, b in data.items()]
    nr = 12 if case == "high" else 0
    card = f"card{nr}"
    base = common["NEW"] + "/drm/"
    panel = base + card + "/" + card + "-DSI-1/"
    node = "dev/dri/" + card
    heap = "dev/dma_heap/qcom,system"
    files = {
        **props, "sys/module/msm_drm": None, PATH: "\n",
        "houji/msm_kgsl.ko": b"stub", "houji/fw.sha256": "".join(lines),
        node: (226, nr), base + card + "/dev": f"226:{nr}\n",
        panel + "status": "connected\n", panel + "modes": "1200x2670x60cmd\n1200x2670x120cmd\n",
        "sys/class/dma_heap/qcom,system/dev": "248:2\n", heap: (248, 2),
        "staged/dev": "254:0\n", "pending": (254, 0),
    }
    sources = ["vendor/firmware/" + f for f in NAMES[:2]] + ["odm/firmware/" + NAMES[-1]]
    for path, value in zip(sources, data.values()):
        files[path] = value
    if case in ("existing", "conflict"):
        for name, value in data.items():
            files["supply/" + name] = value
        if case == "conflict":
            files["supply/" + NAMES[1]] = "other version"
    remove = {"no_manifest": "houji/fw.sha256", "no_module": "houji/msm_kgsl.ko",
              "no_module_drm": "sys/module/msm_drm", "missing_drm": base + card + "/dev",
              "no_device": node, "no_mode": panel + "modes", "missing_heap": heap,
              "missing_sqe": sources[0], "missing_gmu": sources[1], "missing_zap": sources[2],
              "absent_path": PATH}
    if case in remove:
        files.pop(remove[case])
    if case in ("late_card", "late_both"):
        files["pending_card"], files["dev/dri"] = files.pop(node), None
    if case in ("late_heap", "late_both"):
        files["pending_heap"], files["dev/dma_heap"] = files.pop(heap), None
    if case == "vendor_odm":
        files["vendor/odm/firmware/" + NAMES[2]] = files.pop(sources[2])
    if case == "all_odm":
        for i in (0, 1):
            files["odm/firmware/" + NAMES[i]] = files.pop(sources[i])
    if case == "shadowed":
        files["vendor/firmware/" + NAMES[2]] = "mismatch"
    if case == "both_wrong":
        files[node], files[base + card + "/dev"] = (226, 1), "226:1\n"
    changes = {
        "old_class": ("sys/class/kgsl/kgsl-3d0", None), "old_kgsl": ("sys/module/msm_kgsl", None),
        "old_driver": (DRIVERS + "/kgsl-3d", None), "old_device": ("dev/kgsl-3d0", (254, 0)),
        "soc_at_zero": (SOC + "@0", None), "other_model": (DT + "/model", b"other\0"),
        "bad_gpu": (K + "/compatible", b"other\0"), "bad_gmu": (G + "/compatible", b"other\0"),
        "bad_chip": (K + "/qcom,chipid", b"C\x05\x14\x02"),
        "active_gpu": (SOC + "/gpu@3d00000/status", b"okay\0"),
        "active_gmu": (SOC + "/gmu@3d6a000/status", b"okay\0"), "off_kgsl": (K + "/status", b"disabled\0"),
        "off_gmu": (G + "/status", b"disabled\0"), "old_mdss": (common["OLD"], None),
        "extra_card": (base + "card2", None), "disconnected": (panel + "status", "disconnected\n"),
        "wrong_mode": (panel + "modes", "1200x2670x120video\n"), "wrong_minor": (node, (226, 1)),
        "stale_device": (node, "regular"), "bad_major": (base + card + "/dev", "0:0\n"),
        "malformed_dev": (base + card + "/dev", "226:00\n"), "old_heap": (heap, (248, 0)),
        "neighbor_heap": (heap, (248, 3)),
        "corrupt_sqe": (sources[0], "broken"), "corrupt_zap": (sources[2], "broken"),
        "bad_count": ("houji/fw.sha256", "".join(lines[:2])),
        "duplicate": ("houji/fw.sha256", "".join(lines + lines[:1])),
        "wrong_order": ("houji/fw.sha256", "".join(reversed(lines))),
        "missing_dir": (PATH, "/not-present\n"), "stale_kgsl": ("pending", "regular"),
        "stale_minor": ("pending", (254, 1)),
    }
    if case in changes:
        path, value = changes[case]
        files[path] = value
    if early:
        files = {path: v for path, v in files.items() if not path.startswith(("vendor/", "odm/", "houji/fw."))}
        if case != "no_force":
            files[CONFIG + "force_sysfs_fallback"] = {"forced": "1\n", "unknown_force": "2\n"}.get(case, "0\n")
        if case != "no_ignore":
            files[CONFIG + "ignore_sysfs_fallback"] = "1\n" if case == "ignored" else "0\n"
        if case == "external_path":
            files[PATH] = "/run/fw\n"
    return files


STUB = r"""
stall() { IFS= read -r x < stall; }
fake_load() {
    echo LOAD
    [ "$#" = 2 ] && [ "$1" = "$res/msm_kgsl.ko" ] && [ "$2" = houji_skip_snapshot=1 ] &&
        [ -e "$once/before" ] || return 54
    if [ "$early" = yes ]; then
        [ ! -e "$once/path" ] && [ ! -e "$once/fw" ] && [ ! -e "$res/fw.sha256" ] &&
            [ ! -e vendor ] && [ ! -e odm ] && [ -z "$(cat "$fwpath")" ] || return 55
    else
        verified "$(cat "$fwpath")" || return 56
    fi
    [ "$case_id" != load_failed ] || return 2
    [ "$case_id" = no_kgsl ] && return 0
    mkdir "$sys/module/msm_kgsl" "$sys/class/kgsl" "$drivers/kgsl-3d" || return 3
    mv staged "$sys/class/kgsl/kgsl-3d0" || return 4
    [ "$case_id" = no_binding ] && return 0
    p=$sys/class/kgsl/kgsl-3d0/device
    mkdir "$p" && ln -s "$gpu" "$p/of_node" && ln -s "$drivers/kgsl-3d" "$p/driver" || return 5
    [ "$case_id" = no_gmu ] && return 0
    q=$drivers/adreno-gen7-gmu/3d68000.qcom,gmu
    mkdir -p "$q" && ln -s "$gmu" "$q/of_node" || return 6
    case "$case_id" in
        alternative_name) mv "$q" "$drivers/adreno-gen7-gmu/other-name";;
        wrong_gmu) ln -snf "$gpu" "$q/of_node";;
        wrong_gpu) ln -snf "$gmu" "$p/of_node";;
        wrong_driver) ln -snf "$q" "$p/driver";;
        lost_display) mv dev/dri/card0 gone;;
        lost_heap) mv dev/dma_heap/qcom,system gone;;
        changed_path) echo /other > "$fwpath";;
        ignore_changed) echo 1 > "$fwconfig/ignore_sysfs_fallback";;
        change_fw) echo corrupt > "$(cat "$fwpath")/gen70900_sqe.fw";;
        reindexed)
            d=$mdp/drm
            mv "$d/card0" "$d/card1"
            mv "$d/card1/card0-DSI-1" "$d/card1/card1-DSI-1"
            mv dev/dri/card0 dev/dri/card1;;
        no_kgsl_node|late) return 0;;
    esac
    mv pending dev/kgsl-3d0
}
sleep() {
    if [ "$case_id" = late ] && [ "$1" = 1 ] && [ -c pending ]; then mv pending dev/kgsl-3d0; fi
    if [ "$1" = 1 ] && [ -c pending_heap ]; then mv pending_heap dev/dma_heap/qcom,system
    elif [ "$1" = 1 ] && [ -c pending_card ]; then mv pending_card dev/dri/card0; fi
    /bin/usleep 10000
}
"""


def mock():
    src = (HERE / "graphics-ready.sh").read_text(encoding="utf8")
    changes = {"\n" + name + "=/": "\n" + name + "=$PWD/"
               for name in ("sys", "dev", "res", "vendor", "odm", "vendor_odm", "fwconfig")}
    changes.update({'[ "$#" = 0 ]': STUB + '\n[ "$#" = 0 ]',
                    "bounded 40 insmod insmod": "bounded 40 insmod fake_load",
                    'log "start $phase"': 'log "start $phase"\n    if [ "$case_id" = "timeout-$phase" ]; '
                                          'then ticks=2; set -- stall; fi',
                    'absent || fail "KGSL raced"': '[ "$case_id" != race ] || mkdir "$sys/module/msm_kgsl"\n'
                                                   'absent || fail "KGSL raced"'})
    for a, b in changes.items():
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    return src


def guest(binary, props, early=False):
    cases = EARLY if early else CASES
    init = """#!/bin/busybox sh
export PATH=/bin
/bin/busybox mount -t proc proc /proc
/bin/busybox --install -s /bin
export case_id
for case_id in """ + " ".join(cases) + """; do
    cd /cases/$case_id || break
    mkfifo stall || break
    case "$case_id" in existing|conflict) echo "$PWD/supply" > """ + PATH + """;; esac
    echo "BEGIN $case_id"
    set -- """ + ("--before-init" if early else "") + """
    case "$case_id" in
        wrong_option) set -- --bad;;
        extra_option) set -- --before-init extra;;
    esac
    sh /graphics "$@"
    echo "END $?"
    sh /graphics "$@"
    echo "REPLAY $?"
    case "$case_id" in existing|conflict)
        [ "$(cat """ + PATH + """)" = "$PWD/supply" ] && [ ! -e dev/.houji-graphics/fw ] || break;;
    esac
done
echo "DONE $case_id"
sleep 1
poweroff -f
"""
    files = {"bin": None, "dev": None, "proc": None, "dev/console": (5, 1), "dev/null": (1, 3),
             "bin/busybox": binary, "init": init, "graphics": mock(), "cases": None}
    for case in cases:
        for key, val in fixture(case, props, early).items():
            path = f"cases/{case}/{key}"
            for m in re.finditer("/", path):
                files.setdefault(path[:m.start()], None)
            files[path] = val
    return common["archive"](files)


def verify(log, early=False):
    cases = EARLY if early else CASES
    assert "DONE " + list(cases)[-1] in log and not re.search("Kernel panic|Oops:|BUG:|WARNING:", log), log[-1200:]
    errors = []
    for case, result in cases.items():
        assert log.count("BEGIN " + case + "\n") == 1, case
        part = log.split("BEGIN " + case + "\n")[-1].split("\nBEGIN ")[0]
        try:
            body, replay = part.split("\nEND ")
            rc, replay = replay.split("\n", 1)
            repeat = "arguments" if result == "arguments" else "already attempted or no device filesystem"
            assert f"HOUJI-GRAPHICS: FAILED {repeat}\nREPLAY 1" in replay
            assert ("firmware deferred to Android" in body) == (early and result == "REGISTERED")
            assert rc == ("0" if result == "REGISTERED" else "124" if result.startswith("TIMEOUT ") else "1")
            if result == "REGISTERED":
                n = 12 if case == "high" else 0
                assert body.endswith(f"REGISTERED card{n}-DSI-1 kgsl-3d0 qcom,system")
            else:
                expected = result if result.startswith("TIMEOUT") else "FAILED " + result
                assert "HOUJI-GRAPHICS: " + expected in body and "REGISTERED" not in part
            phase = {"REGISTERED": "devices", "KGSL raced": "firmware"}.get(result, result.removeprefix("TIMEOUT "))
            phases = PHASES[:PHASES.index(phase) + 1] if phase in PHASES else []
            assert re.findall("HOUJI-GRAPHICS: start (\\w+)", part) == phases
            assert part.count("\nLOAD\n") == int("insmod" in phases and case != "timeout-insmod")
        except (ValueError, AssertionError):
            errors.append(case + "\n" + part[:480])
    assert not errors, f"{len(errors)} unexpected results\n" + "\n".join(errors[:4])
    print(f"PASS {len(cases)} {'early' if early else 'late'} graphics cases and repeat refusals")


if __name__ == "__main__":
    common["run"](__doc__, guest, tree, verify)
    common["run"](__doc__, lambda b, p: guest(b, p, True), tree, lambda log: verify(log, True))
