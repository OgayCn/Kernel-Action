#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the actual temporary PID 1. Synthetic data, no disk, network or phone."""
import argparse
import os
from pathlib import Path
import re
import runpy
import shutil
import struct
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
common = runpy.run_path(str(HERE / "test-handoff.py"))
alternates = {
    "legacy_recovery": "sbin/recovery", "recovery_binary": "system/bin/recovery",
    "root_fstab": "fstab.qcom", "odm_fstab": "odm/etc/fstab.qcom",
    "vendor_fstab": "vendor/etc/fstab.qcom", "system_fstab": "system/etc/fstab.qcom",
    "early_system_fstab": "first_stage_ramdisk/system/etc/fstab.qcom",
}
cases = {
    "normal": "init", "foreign": "stopped", "old_attempt": "prior-attempt", "crash": "prior-dmesg",
    "binary": "prior-attempt", "old_unrelated": "init",
    "missing_config": "prerequisites", "wrong_device": "prerequisites", "extra_device": "prerequisites",
    "recovery": "prerequisites", "missing_fstab": "prerequisites", "no_init": "prerequisites",
    "wrong_hardware": "prerequisites", "wrong_suffix": "prerequisites", "cmd_charger": "prerequisites",
    "cmd_other_device": "prerequisites", "cmd_other_board": "prerequisites", "cmd_valid": "init",
    "missing_device": "prerequisites", "multi_device": "prerequisites", "multi_mode": "prerequisites",
    "multi_suffix": "prerequisites", "multi_force": "prerequisites", "bootloader": "init",
    "wrong_fb": "prompt-unavailable", "dummy_vt": "prompt-unavailable", "no_fbcon": "prompt-unavailable",
    "no_key": "prompt-unavailable", "two_keys": "prompt-unavailable", "late_prompt": "init",
    "cmd_force": "prerequisites", **dict.fromkeys(alternates, "prerequisites"),
    "slot_b": "init", "slot_cmd": "init", "slot_both": "init", "slot_conflict": "prerequisites",
    "slot_absent": "prerequisites", "slot_invalid": "prerequisites", "slot_array": "prerequisites",
    "slot_cmd_invalid": "prerequisites", "slot_cmd_repeat": "prerequisites",
    "bad_alias": "prerequisites", "cmd_bad_alias": "prerequisites",
    "no_release": "no-request", "repeat": "no-request", "wrong_key": "no-request", "truncated": "no-request",
    "dropped": "no-request", "held": "no-request", "held_repress": "init", "idle": "no-request",
    "not_evdev": "no-request",
    "guard": "storage-failed", "display": "display-failed", "gpu": "gpu-failed",
    "changed": "storage-changed", "observe_failed": "init", "busy": "cleanup-failed", "bad_interpreter": "exec-failed",
}

init = r"""#!/houji/bin/busybox sh
exec </dev/null >/dev/console 2>&1
export PATH=/houji/bin
[ "$$" = 1 ] && [ "$#" = 0 ] && [ ! -e /proc/mounts ] && [ ! -e /sys/kernel ] &&
    [ ! -e /dev/.houji-state ] && [ ! -e /dev/kmsg ] || exit 1
echo "STUB_INIT_OK"
poweroff -f
"""

def event(code, value):
    return struct.pack("<qqHHi", 0, 0, 1, code, value)


def add_bootconfig(rd, mode):
    # Let the tested kernel, including its XBC parser and procfs formatter,
    # supply the actual input seen by prepare.sh. Synthetic bootloader fields.
    if mode == "missing_config":
        return rd
    config = "androidboot.hardware=qcom\nandroidboot.load_modules_parallel=true\n"
    if mode != "missing_device":
        config += "androidboot.boot_devices=soc/1d84000.ufshc\n"
    config += "androidboot.bootdevice=" + ("other" if mode == "bad_alias" else "1d84000.ufshc") + "\n"
    if mode not in ("slot_absent", "slot_cmd"):
        slot = {"slot_b": "_b", "slot_invalid": "_x", "slot_array": "_a,_b"}.get(mode, "_a")
        config += "androidboot.slot_suffix="+slot+"\n"
    if mode != "bootloader":
        config += "androidboot.force_normal_boot=0\n"
    if mode == "wrong_hardware":
        config = config.replace("qcom", "other")
    if mode == "wrong_device":
        config = config.replace("1d84000", "1d84001")
    config += {
        "wrong_suffix": "androidboot.fstab_suffix=other\n",
        "extra_device": "androidboot.boot_devices=other\n",
        "multi_device": "androidboot.boot_devices+=other\n",
        "multi_mode": "androidboot.mode=normal,charger\n",
        "multi_suffix": "androidboot.fstab_suffix=qcom,other\n",
        "multi_force": "androidboot.force_normal_boot+=1\n",
        "recovery": "androidboot.mode=recovery\n",
    }.get(mode, "")
    data = config.encode("ascii")
    data += bytes(-(len(rd)+len(data)) % 4)
    return rd + data + struct.pack("<II", len(data), sum(data)) + b"#BOOTCONFIG\n"


def guest(binary, starter, volume, fixture, release, mode):
    prep = (HERE / "prepare.sh").read_text(encoding="utf8")
    if mode != "foreign":
        # Keep these changes inside this synthetic guest, never the actual ramdisk.
        begin, end = prep.index("board() {"), prep.index("android() {")
        prep = prep[:begin] + 'board() { grep -q linux,dummy-virt /sys/firmware/devicetree/base/compatible; }\n' + prep[end:]
        prep = prep.replace("pstore=/sys/fs/pstore", "pstore=/fixtures/old")
        prep = prep.replace("/dev/pmsg0", "/dev/console")
        prep = prep.replace("/sys/class/graphics/", "/fixtures/graphics/")
        prep = prep.replace("/sys/class/vtconsole/", "/fixtures/vtconsole/")
        assert 'sleep 1 || return 1' in prep
        delay = "sleep 0.1 || return 1"
        if mode == "late_prompt":
            delay = """case "$tries" in
                2) echo msmdrmfb >/fixtures/graphics/fb0/name ;;
                3) echo 1 >/fixtures/vtconsole/vtcon7/bind ;;
                4) echo gpio-keys >/fixtures/input/event1/device/name ;;
                esac"""
        prep = prep.replace("sleep 1 || return 1", delay)
        prep = prep.replace("for item in /sys/class/input/event*; do", "for item in /fixtures/input/event*; do")
        assert "event=/dev/input/" in prep
        prep = prep.replace("event=/dev/", "event=/fixtures/dev/")
        prep = prep.replace('[ -c "$event" ]', '[ -f "$event" ]')
        prep = prep.replace("/dev/tty1", "/dev/console")
        prep = prep.replace("/sys/module/ufshcd_core/parameters", "/fixtures/ufs")
        if mode != "not_evdev":
            arg = "held" if mode in ("held", "held_repress") else mode
            prep = prep.replace("/houji/volume <", f"/houji/test-volume {arg} <")
    press, release_key = event(115, 1), event(115, 0)
    feed = {"no_release": press, "repeat": event(115, 2) + release_key, "wrong_key": event(114, 1)+release_key,
            "held": press+release_key, "held_repress": press+release_key+press+release_key,
            "dropped": press+struct.pack("<qqHHi", 0, 0, 0, 3, 0)+release_key,
            "truncated": press+release_key[:-1]}.get(mode, release_key+press+release_key)
    before = 'echo GUARD >/dev/console\nmkdir /dev/.houji-storage || exit 1\necho fixed >/dev/.houji-storage/expected\n'
    display = '[ "$HOUJI_NATIVE_REPORT" = 1 ] || exit 1\necho SDE >/dev/console\n'
    gpu = 'echo KGSL >/dev/console\n[ "$#" = 1 ] && [ "$1" = --before-init ] || exit 1\n'
    obs = 'echo "HOUJI-OBSERVE: counters=unknown"\n'
    touch = 'echo "HOUJI-TOUCH: passive bound=unknown"\n'
    if mode == "busy":
        gpu += 'mkdir -p /dev/test && mount -t tmpfs tmpfs /dev/test || exit 1\n'
    if mode == "guard":
        before += "exit 7\n"
    if mode == "display":
        display += "exit 124\n"
    if mode == "gpu":
        gpu += "exit 1\n"
    if mode == "observe_failed":
        obs = "exit 1\n"
    blobs = {"dev/null": (1, 3), "dev/console": (5, 1), "init": init, "houji/start": starter,
             "houji/bin/busybox": binary, "houji/prepare.sh": prep,
             "houji/volume": volume, "houji/test-volume": fixture,
             "houji/guard-storage.sh": before, "houji/sde-handoff.sh": display,
             "houji/graphics-ready.sh": gpu, "houji/observe.sh": obs, "houji/touch-passive.sh": touch,
             "houji/msm_drm.ko": "fixture", "houji/msm_kgsl.ko": "fixture",
             "first_stage_ramdisk/fstab.qcom": "fixture",
             f"lib/modules/{release}/modules.load": "fixture", f"lib/modules/{release}/modules.dep": "fixture",
             "fixtures/old": None,
             "fixtures/graphics/fb0/name": "other\n" if mode in ("wrong_fb", "late_prompt") else "msmdrmfb\n",
             "fixtures/vtconsole/vtcon0/name": "(S) dummy device\n", "fixtures/vtconsole/vtcon0/bind": "1\n",
             "fixtures/vtconsole/vtcon7/name": "(S) dummy device\n" if mode == "dummy_vt" else "(M) frame buffer device\n",
             "fixtures/vtconsole/vtcon7/bind": "0\n" if mode in ("no_fbcon", "late_prompt") else "1\n",
             "fixtures/input/event1/device/name": "other\n" if mode in ("no_key", "late_prompt") else "gpio-keys\n",
             "fixtures/dev/input/event1": feed, "fixtures/ufs/houji_overlay": "Y\n",
             "fixtures/ufs/houji_blocked_writes": "0\n", "fixtures/ufs/houji_blank": "other\n" if mode == "changed" else "fixed\n"}
    if mode == "two_keys":
        blobs["fixtures/input/event2/device/name"] = "gpio-keys\n"
        blobs["fixtures/dev/input/event2"] = feed
    if mode == "old_attempt":
        blobs["fixtures/old/pmsg-ramoops-0"] = b"\0HOUJI-NATIVE: attempt\n"
    if mode == "binary":
        blobs["fixtures/old/pmsg-ramoops-0"] = b"\x03\xff\x00\x0cHOUJI-NATIVE: attempt\n"
    if mode == "old_unrelated":
        blobs["fixtures/old/console-ramoops-0"] = b"\x00\xff unrelated\n"
    if mode in alternates:
        blobs[alternates[mode]] = "fixture"
    if mode == "crash":
        blobs["fixtures/old/dmesg-ramoops-0"] = "fixture"
    if mode == "bad_interpreter":
        blobs["init"] = "#!/absent/interpreter\n"
    for which, path in [("missing_fstab", "first_stage_ramdisk/fstab.qcom"), ("no_init", "init")]:
        if mode == which:
            del blobs[path]
    entries = {}
    for path, value in blobs.items():
        for m in re.finditer("/", path):
            entries.setdefault(path[:m.start()], None)
        entries[path] = value
    return common["archive"](entries, executables=("houji/bin/busybox", "houji/start", "init", "houji/volume", "houji/test-volume"))


def run(args, mode, expected, binary, starter, release):
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)
        rd = guest(binary, starter, args.volume.read_bytes(), args.test_volume.read_bytes(), release, mode)
        (path / "ramdisk").write_bytes(add_bootconfig(rd, mode))
        extra = {"cmd_charger": "androidboot.mode=charger", "cmd_force": "androidboot.force_normal_boot=1",
                 "slot_cmd": "androidboot.slot_suffix=_b", "slot_both": "androidboot.slot_suffix=_a",
                 "slot_conflict": "androidboot.slot_suffix=_b", "slot_cmd_invalid": "androidboot.slot_suffix=b",
                 "slot_cmd_repeat": "androidboot.slot_suffix=_a androidboot.slot_suffix=_a",
                 "cmd_bad_alias": "androidboot.bootdevice=other",
                 "cmd_other_device": "androidboot.boot_devices=soc/1d84001.ufshc",
                 "cmd_other_board": "androidboot.hardware=other",
                 "cmd_valid": "androidboot.mode=normal androidboot.fstab_suffix=qcom"}.get(mode, "")
        env = dict(os.environ, HOME=temp, USERPROFILE=temp, TEMP=temp, TMP=temp, APPDATA=temp, LOCALAPPDATA=temp)
        cmd = [args.qemu.resolve(), "-no-user-config", "-nodefaults", "-display", "none", "-monitor", "none",
               "-nic", "none", "-serial", "stdio", "-no-reboot", "-accel", "tcg", "-machine", "virt,gic-version=3",
               "-cpu", "max", "-smp", "2", "-m", "2G", "-kernel", args.kernel.resolve(), "-initrd", "ramdisk",
               "-append", "console=ttyAMA0 rdinit=/houji/start panic=-1 loglevel=3 bootconfig " + extra]
        out = path / "output"
        with out.open("wb") as stream, subprocess.Popen(cmd, cwd=temp, env=env, stdin=subprocess.DEVNULL,
                stdout=stream, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as p:
            try:
                end = time.monotonic() + 60
                while p.poll() is None and time.monotonic() < end:
                    time.sleep(0.15)
                    if re.search(rb"HOUJI-NATIVE: (?:mount-failed|stopped|cleanup-failed|exec-failed)", out.read_bytes()):
                        # Deliberate PID 1 hold. Only stop our own disposable guest.
                        time.sleep(0.3)
                        break
            finally:
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=10)
        log = out.read_text(encoding="utf8", errors="replace").replace("\r", "")
    assert not re.search("Kernel panic|BUG:|Oops:|WARNING:", log), (mode, log[-1000:])
    assert log.count("HOUJI-NATIVE: preparing\n") == 1, (mode, log[-1000:])
    assert log.count("STUB_INIT_OK\n") == int(expected == "init"), (mode, log[-1000:])
    if expected != "init":
        assert f"HOUJI-NATIVE: {expected}\n" in log, (mode, log[-1000:])
    if expected in ("init", "cleanup-failed", "exec-failed"):
        assert log.count("HOUJI-NATIVE: handoff\n") == 1, (mode, log[-1000:])
    else:
        assert "HOUJI-NATIVE: handoff" not in log and "HOUJI-NATIVE: stopped" in log, (mode, log[-1000:])
    last = {"init": 3, "storage-failed": 1, "display-failed": 2, "gpu-failed": 3,
            "storage-changed": 3, "cleanup-failed": 3, "exec-failed": 3}.get(expected, 0)
    assert re.findall("^(GUARD|SDE|KGSL)$", log, re.M) == ["GUARD", "SDE", "KGSL"][:last], (mode, log[-1000:])
    if last >= 2:
        assert "HOUJI-TOUCH: passive bound=unknown" in log, (mode, log[-1000:])
    print("PASS", mode, expected, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kernel", required=True, type=Path)
    p.add_argument("--ramdisk", required=True, type=Path)
    p.add_argument("--starter", required=True, type=Path)
    p.add_argument("--volume", required=True, type=Path)
    p.add_argument("--test-volume", required=True, type=Path)
    p.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    args = p.parse_args()
    if not args.qemu:
        p.error("QEMU missing")
    bb = common["busybox"](args.ramdisk)
    release = (args.kernel.parent / "release.txt").read_text().strip()
    for name, result in cases.items():
        run(args, name, result, bb, args.starter.read_bytes(), release)
