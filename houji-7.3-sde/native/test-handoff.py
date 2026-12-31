#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the real BusyBox handoff in disposable RAM-only arm64 guests."""
import argparse
import gzip
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
OLD = "sys/bus/platform/drivers/msm-mdss/ae00000.display-subsystem"
NEW = "sys/bus/platform/drivers/msm_drm/ae00000.qcom,mdss_mdp"
DT = "sys/firmware/devicetree/base"
HOLDER = DT + "/sde-holder"
MDP = HOLDER + "/qcom,mdss_mdp@ae00000"
DSI = HOLDER + "/qcom,dsi-display-primary"
CTRL = HOLDER + "/qcom,mdss_dsi_ctrl0@ae94000"
PHY = HOLDER + "/qcom,mdss_dsi_phy0@ae95500"
SMMU = HOLDER + "/qcom,smmu_sde_unsec_cb"
PANEL = MDP + "/qcom,mdss_dsi_n3_42_0d_0a_dsc_cmd"
FIRST = PANEL + "/qcom,mdss-dsi-display-timings/timing@0"
PHASES = ["board", "upstream", "console", "unbind", "release", "insmod", "vendor"]
GROUPS = {
    "READY": "normal same_index index_zero no_console console_off late_old late_release late_vendor explicit_status",
    "already attempted": "duplicate",
    "module": "no_module empty_module",
    "SDE present": "preloaded bound",
    "board": "other_model soc_at_zero no_soc active_holder wrong_panel bad_dsi bad_mdp "
             "bad_id stock_spr dsc12 wrong_chroma missing_timing no_smmu disabled_display "
             "bad_control disabled_phy bad_phy wrong_width wrong_height",
    "upstream": "missing_old old_not_connected stale_old missing_device regular_device "
                "old_no_modes old_no_dsi",
    "cannot release": "no_unbind",
    "console": "bad_bind missing_bind",
    "unbind": "unbind_failure",
    "release": "still_bound stale_class stale_node reappeared",
    "insmod": "insmod_failure",
    "module state": "no_module_sysfs",
    "vendor": "no_bind other_card wrong_driver extra_card wrong_minor no_device "
              "no_modes wrong_mode stale_modes bad_suffix no_120 unplugged unknown_status no_dsi",
    "binding changed": "lost_binding",
}
CASES = {case: outcome for outcome, cases in GROUPS.items() for case in cases.split()}
CASES.update({"timeout-" + phase: "TIMEOUT " + phase for phase in PHASES})


def busybox(rd):
    """Only take the static executable from the existing CI archive."""
    data = gzip.decompress(rd.read_bytes())
    pos = 0
    while data[pos:pos + 6] == b"070701":
        fields = [int(data[p:p + 8], 16) for p in range(pos + 6, pos + 110, 8)]
        name = data[pos + 110:pos + 109 + fields[11]]
        pos = (pos + 110 + fields[11] + 3) & ~3
        if name in (b"bin/busybox", b"./bin/busybox"):
            binary = data[pos:pos + fields[6]]
            assert binary[:4] == b"\x7fELF" and binary[18:20] == b"\xb7\0"
            return binary
        pos = (pos + fields[6] + 3) & ~3
    raise ValueError("CI ramdisk does not contain arm64 bin/busybox")


def archive(entries, *, executables=("init", "bin/busybox")):
    out = bytearray()
    for ino, (path, value) in enumerate([*entries.items(), ("TRAILER!!!", b"")], 1):
        name = path.encode() + b"\0"
        major = minor = 0
        mode = stat.S_IFREG | (0o755 if path in executables else 0o644)
        if value is None:
            mode, value = stat.S_IFDIR | 0o755, b""
        elif isinstance(value, tuple):
            (major, minor), value, mode = value, b"", stat.S_IFCHR | 0o600
        elif isinstance(value, str):
            value = value.encode()
        fields = (ino, mode, 0, 0, 1, 0, len(value), 0, 0, major, minor, len(name), 0)
        out += b"070701" + "".join(f"{word:08x}" for word in fields).encode() + name
        out += b"\0" * (-len(out) % 4)
        out += value
        out += b"\0" * (-len(out) % 4)
    return gzip.compress(out, mtime=0)


def device_tree(dtb):
    read = runpy.run_path(str(HERE.parent / "dts/n3-rgb.py"))["read"]
    tree, _ = read(dtb)
    assert "/soc" in tree and "/soc@0" not in tree
    assert "/soc/qcom,kgsl-3d0@3d00000" in tree
    assert "qcom,spr-pack-type" not in tree[PANEL[len(DT):]]
    paths = {
        DT: ("model",),
        DT + "/soc/display-subsystem@ae00000": ("compatible",),
        HOLDER: ("compatible", "status"),
        MDP: ("compatible", "phandle"),
        DSI: ("compatible", "label", "qcom,mdp", "qcom,dsi-default-panel", "qcom,dsi-ctrl", "qcom,dsi-phy"),
        CTRL: ("phandle",),
        PHY: ("phandle",),
        SMMU: (),
        PANEL: ("phandle", "mi,panel-id", "qcom,mdss-dsi-panel-type"),
        FIRST: ("qcom,mdss-dsc-version", "qcom,src-chroma-format", "qcom,mdss-dsi-panel-width",
                "qcom,mdss-dsi-panel-height"),
    }
    files = {}
    for path, keys in paths.items():
        props = tree[path[len(DT):]]
        files[path] = None
        for key in keys:
            files[path + "/" + key] = props[key]
        if "status" in props:
            files[path + "/status"] = props["status"]
    return files


def fixture(case, tree):
    d = {
        "module": b"fixture", "sys/module": None,
        **tree,
        "sys/class/vtconsole/vtcon0/name": "(S) dummy device\n", "sys/class/vtconsole/vtcon0/bind": "1\n",
        "sys/class/vtconsole/vtcon1/name": "(M) frame buffer device\n", "sys/class/vtconsole/vtcon1/bind": "1\n",
        OLD.rsplit("/", 1)[0] + "/unbind": "", "dev/dri/card3": (226, 3), "sys/class/drm/card3": None,
        "sys/class/drm/card1-DSI-1/status": "connected\n", "dev/dri/card1": (226, 1),
        "sys/class/drm/card1-DSI-1/modes": "1200x2670\n",
    }
    upstream = OLD + "/ae01000.display-controller/drm/card3/card3-DSI-1"
    d[upstream + "/status"] = "connected\n"
    d[upstream + "/modes"] = "1200x2670\n"
    target = 3 if case == "same_index" else 0 if case == "index_zero" else 12
    card = f"card{target}"
    vendor = f"staged/drm/{card}/{card}-DSI-1"
    d[vendor + "/status"] = "connected\n"
    d[vendor + "/modes"] = "1200x2670x120cmd\n1200x2670x60cmd\n"
    d["staged/drm/renderD128"] = None
    d["staged/drm/card7-not-a-primary"] = None
    d["pending_node"] = (226, target)
    remove = {
        "no_module": "module", "no_soc": DT + "/soc", "missing_timing": FIRST, "no_smmu": SMMU,
        "missing_old": OLD, "missing_device": "dev/dri/card3", "old_no_modes": upstream + "/modes",
        "old_no_dsi": upstream, "no_unbind": OLD.rsplit("/", 1)[0] + "/unbind",
        "missing_bind": "sys/class/vtconsole/vtcon1/bind", "no_console": "sys/class/vtconsole",
        "no_modes": vendor + "/modes", "no_dsi": vendor,
    }
    if case in remove:
        prefix = remove[case]
        d = {k: v for k, v in d.items() if k != prefix and not k.startswith(prefix + "/")}
    updates = {
        "duplicate": ("dev/.houji-sde-once", None), "empty_module": ("module", b""),
        "preloaded": ("sys/module/msm_drm", None), "bound": (NEW, None),
        "other_model": (DT + "/model", b"Xiaomi 14 Pro\0"), "soc_at_zero": (DT + "/soc@0", None),
        "active_holder": (HOLDER + "/status", b"okay\0"),
        "wrong_panel": (DSI + "/qcom,dsi-default-panel", b"\0\0\0\1"),
        "bad_mdp": (DSI + "/qcom,mdp", b"\0\0\0\1"), "bad_dsi": (DSI + "/label", b"secondary\0"),
        "explicit_status": (CTRL + "/status", b"okay\0"),
        "disabled_display": (DSI + "/status", b"disabled\0"),
        "bad_control": (DSI + "/qcom,dsi-ctrl", b"\0\0\0\1"),
        "disabled_phy": (PHY + "/status", b"disabled\0"), "bad_phy": (PHY + "/phandle", b"\0\0\0\2"),
        "wrong_width": (FIRST + "/qcom,mdss-dsi-panel-width", bytes(4)),
        "wrong_height": (FIRST + "/qcom,mdss-dsi-panel-height", bytes(4)),
        "bad_id": (PANEL + "/mi,panel-id", bytes(8)), "stock_spr": (PANEL + "/qcom,spr-pack-type", b"pentile\0"),
        "dsc12": (FIRST + "/qcom,mdss-dsc-version", b"\0\0\0\x12"),
        "wrong_chroma": (FIRST + "/qcom,src-chroma-format", b"\0\0\0\1"),
        "stale_old": ("dev/dri/card3", (226, 2)), "regular_device": ("dev/dri/card3", b""),
        "old_not_connected": (upstream + "/status", "disconnected\n"),
        "bad_bind": ("sys/class/vtconsole/vtcon1/bind", "?\n"),
        "console_off": ("sys/class/vtconsole/vtcon1/bind", "0\n"),
        "extra_card": ("staged/drm/card20", None), "wrong_minor": ("pending_node", (226, 10)),
        "wrong_mode": (vendor + "/modes", "1200x26700x60cmd\n"),
        "stale_modes": (vendor + "/modes", "1200x2670\n"),
        "bad_suffix": (vendor + "/modes", "1200x2670x120cmd-extra\n"),
        "no_120": (vendor + "/modes", "1200x2670x60cmd\n"),
        "unplugged": (vendor + "/status", "disconnected\n"),
        "unknown_status": (vendor + "/status", "unknown\n"),
    }
    if case in updates:
        k, v = updates[case]
        d[k] = v
    if case == "late_old":
        d["pending_old"] = d.pop("dev/dri/card3")
    return d


# Only in the in-memory guest. No real sysfs, module insertion, DRM opens or disk.
MOCK = r'''
fixture_unbind() {
    [ "$(cat "$drivers/msm-mdss/unbind")" = "$mdss" ] || return 63
    [ "$case_id" = no_console ] || {
        [ "$(cat "$sys/class/vtconsole/vtcon0/bind")" = 1 ] &&
        [ "$(cat "$sys/class/vtconsole/vtcon1/bind")" = 0 ] || return 64
    }
    echo "mock unbind"
    [ "$case_id" != unbind_failure ] || return 1
    [ "$case_id" = still_bound ] || mv "$old" gone || return 61
    [ "$case_id" = stale_class ] || rmdir sys/class/drm/card3 || return 62
    case "$case_id" in stale_node|late_release) return 0;; esac
    mv dev/dri/card3 gone_node
}
fixture_load() {
    if [ "$case_id" = normal ]; then
        [ "$#" = 2 ] && [ "$2" = houji_native_report=1 ] || return 64
        set -- "$1"
    fi
    [ "$#" = 1 ] && [ "$1" = "$PWD/module" ] && released || return 65
    echo "mock insmod"
    [ "$case_id" != insmod_failure ] || return 1
    [ "$case_id" != no_module_sysfs ] || return 0
    mkdir sys/module/msm_drm "$drivers/msm_drm" || return 66
    case "$case_id" in
        no_bind) return 0 ;;
        wrong_driver) mv staged "$drivers/other" ;;
        other_card) mkdir "$new" && mv staged "$drivers/other" ;;
        late_vendor) return 0 ;;
        *) mv staged "$new" ;;
    esac || return 67
    case "$case_id" in
        index_zero) mv pending_node dev/dri/card0 ;;
        same_index) mv pending_node dev/dri/card3 ;;
        no_device) return 0 ;;
        *) mv pending_node dev/dri/card12 ;;
    esac
}
sleep() {
    case "$case_id:$phase" in
        late_old:upstream) mv pending_old dev/dri/card3 ;;
        late_release:release) [ ! -e dev/dri/card3 ] || mv dev/dri/card3 gone_node ;;
        reappeared:release) mv gone "$old" ;;
        late_vendor:vendor) mv staged "$new" && mv pending_node dev/dri/card12 ;;
    esac
    /bin/usleep 1000
}
usleep() { /bin/usleep 10000; }
fixture_stall() { IFS= read -r blocked < stall; }
'''


def mock_script():
    script = (HERE / "sde-handoff.sh").read_text(encoding="utf-8")
    changes = {
        "sys=/sys": "sys=$PWD/sys", "dev=/dev": "dev=$PWD/dev",
        "module=/houji/msm_drm.ko": "module=$PWD/module",
        'echo "$mdss" > "$drivers/msm-mdss/unbind"': 'echo "$mdss" > "$drivers/msm-mdss/unbind" && fixture_unbind',
        'bounded 40 insmod insmod "$module"': 'bounded 40 insmod fixture_load "$module"',
        'log "start $phase"': 'log "start $phase"\n    if [ "$case_id" = "timeout-$phase" ]; then ticks=2; set -- fixture_stall; fi',
        '[ "$#" = 0 ]': MOCK + '\n[ "$#" = 0 ]',
        'IFS= read -r current': '[ "$case_id" != lost_binding ] || mv "$new" lost\nIFS= read -r current',
    }
    for token, replacement in changes.items():
        assert script.count(token) == 1, token
        script = script.replace(token, replacement)
    return script


def guest(binary, tree):
    init = """#!/bin/busybox sh
export PATH=/bin
/bin/busybox mount -t proc proc /proc
/bin/busybox --install -s /bin
export case_id
run_all() {
    for case_id in """ + " ".join(CASES) + """; do
        cd "/cases/$case_id" || return 5
        mkfifo stall || return 6
        echo "BEGIN $case_id"
        if [ "$case_id" = normal ]; then HOUJI_NATIVE_REPORT=1 sh /handoff; else sh /handoff; fi
        echo "END $?"
        sh /handoff
        echo "REPLAY $?"
    done
    echo "DONE"
    /bin/sleep 1
}
run_all
poweroff -f
"""
    files = {"bin": None, "dev": None, "proc": None, "dev/console": (5, 1), "dev/null": (1, 3),
             "bin/busybox": binary, "init": init, "handoff": mock_script(), "cases": None}
    for case in CASES:
        for name, value in fixture(case, tree).items():
            path = f"cases/{case}/{name}"
            for m in re.finditer("/", path):
                files.setdefault(path[:m.start()], None)
            files[path] = value
    return archive(files)


def verify(log):
    failures = []
    assert "DONE" in log and not re.search("Kernel panic|Oops:|BUG:|WARNING:", log), log[-2300:]
    for case, result in CASES.items():
        assert log.count("BEGIN " + case + "\n") == 1, case
        section = log.split("BEGIN " + case + "\n")[-1].split("\nBEGIN ")[0]
        try:
            body, replay = section.split("\nEND ")
            rc, replay = replay.split("\n", 1)
            assert "HOUJI-SDE-EARLY: FAILED already attempted or no devtmpfs\nREPLAY 1" in replay
            assert rc == ("0" if result == "READY" else "124" if result.startswith("TIMEOUT") else "1")
            if result == "READY":
                n = 3 if case == "same_index" else 0 if case == "index_zero" else 12
                assert body.endswith(f"READY msm_drm card{n}-DSI-1 connected 1200x2670")
            else:
                expected = result if result.startswith("TIMEOUT") else "FAILED " + result
                assert ("HOUJI-SDE-EARLY: " + expected) in body and "READY" not in body
            phases = re.findall(r"HOUJI-SDE-EARLY: start (\w+)", body)
            phase = {"READY": "vendor", "cannot release": "upstream", "module state": "insmod",
                     "binding changed": "vendor"}.get(result, result.removeprefix("TIMEOUT "))
            assert phases == (PHASES[:PHASES.index(phase) + 1] if phase in PHASES else [])
            assert body.count("mock unbind") == int("unbind" in phases and case != "timeout-unbind")
            assert body.count("mock insmod") == int("insmod" in phases and case != "timeout-insmod")
        except (AssertionError, ValueError):
            failures.append(f"{case} expected {result}\n{section[:740]}")
    if failures:
        raise AssertionError(f"{len(failures)} failed\n" + "\n".join(failures[:4]))
    print(f"PASS {len(CASES)} BusyBox handoffs, {len(CASES)} duplicate refusals, {len(PHASES)} bounded stages")


def run(description, build_guest, read_tree, check, *, needs_dtb=True):
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    p.add_argument("--dtb", type=Path, required=needs_dtb)
    p.add_argument("--kernel", type=Path, required=True)
    p.add_argument("--ramdisk", type=Path, required=True)
    p.add_argument("--cpu", choices=("cortex-a76", "max"), default="cortex-a76")
    args = p.parse_args()
    if not args.qemu:
        p.error("qemu-system-aarch64 not found")
    with tempfile.TemporaryDirectory() as temp:
        rd = Path(temp) / "guest.cpio.gz"
        rd.write_bytes(build_guest(busybox(args.ramdisk), read_tree(args.dtb)))
        env = dict(os.environ)
        for k in ("HOME", "TEMP", "TMP", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
            env[k] = temp
        cmd = [args.qemu.resolve(), "-no-user-config", "-nodefaults", "-display", "none", "-monitor", "none",
               "-nic", "none", "-serial", "stdio", "-no-reboot", "-accel", "tcg", "-machine", "virt,gic-version=3",
               "-cpu", args.cpu, "-smp", "2", "-m", "2G", "-kernel", args.kernel.resolve(), "-initrd", rd,
               "-append", "console=ttyAMA0 rdinit=/init panic=-1 loglevel=3"]
        proc = subprocess.run(cmd, cwd=temp, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log = proc.stdout.decode(errors="replace").replace("\r", "")
        assert proc.returncode == 0, log[-2400:]
        check(log)


if __name__ == "__main__":
    run(__doc__, guest, device_tree, verify)
