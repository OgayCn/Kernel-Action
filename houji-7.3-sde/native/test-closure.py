#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the open-source fragment standalone and with disposable QEMU UFS fixtures."""
import argparse
import gzip
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
fragment = runpy.run_path(str(HERE / "fragment.py"))
common = fragment["common"]
start = runpy.run_path(str(HERE / "test-start.py"))
graphics = runpy.run_path(str(HERE / "test-graphics-ready.py"))
storage = runpy.run_path(str(HERE / "test-storage.py"))

# Test-only alternative PID 1. No /bin or preinstalled applets. Keep the real
# prepare.sh and each child in place, including their original 0644 modes.
SMOKE = r"""#!/houji/bin/busybox sh
bb=/houji/bin/busybox
export PATH=/houji/bin LC_ALL=C
"$bb" mkdir -p /dev /sys /proc
"$bb" mount -t devtmpfs -o nosuid,noexec devtmpfs /dev
exec </dev/null >/dev/console 2>&1
fail() { echo "CLOSURE_FAIL $*"; "$bb" poweroff -f; }
"$bb" mount -t proc -o nosuid,nodev,noexec proc /proc || fail proc
"$bb" mount -t sysfs -o nosuid,nodev,noexec sysfs /sys || fail sys
"$bb" mount -t pstore -o ro,nosuid,nodev,noexec pstore /sys/fs/pstore || fail pstore
[ ! -e /bin ] && [ ! -e /system/bin ] && [ ! -e /usr/bin ] && [ ! -e /houji/bin/sh ] || fail unexpected
"$bb" grep -q linux,dummy-virt /sys/firmware/devicetree/base/compatible || fail machine
# This is not a phone. Reject it only after prepare.sh installs its applets.
"$bb" sh /houji/prepare.sh
[ "$?" = 1 ] && [ -d /dev/.houji-state ] || fail prepare
for app in awk cat cmp cp dd grep insmod ln mkdir mkfs.vfat mount readlink sed sh sleep stat timeout tr umount uname usleep wc; do
    [ -x "/houji/bin/$app" ] && [ "/houji/bin/$app" -ef "$bb" ] || fail "missing $app"
done
[ "$(command -v sh)" = /houji/bin/sh ] || fail sh
cd /dev/.houji-state || fail cwd
for script in /houji/*.sh; do
    [ "$(stat -c %a "$script")" = 644 ] && sh -n "$script" || fail "$script"
done
[ ! -f /houji/sample-progress.sh ] && [ ! -d /sys/kernel/debug/houji-touch ] || fail debug
fw=/proc/sys/kernel/firmware_config
[ -w "$fw/force_sysfs_fallback" ] && [ "$(cat "$fw/ignore_sysfs_fallback")" = 0 ] || fail firmware
path=$(cat /sys/module/firmware_class/parameters/path) && [ -z "$path" ] || fail path
sleep 0.1 && usleep 1000 && timeout -s KILL 2 sh -c 'exit 0' || fail timer
dd if=/dev/zero bs=4096 count=256 2>/dev/null | cmp -s -n 1048576 - /dev/zero || fail sample
[ "$(stat -c '%t:%T' /dev/null)" = 1:3 ] && [ "$(readlink -f /sys/bus/platform)" = /sys/bus/platform ] || fail sys
echo APPLETS_OK
# No UDC, disks or phone hardware. Every hardware stage must stop early.
for udc in /sys/class/udc/*; do [ ! -d "$udc" ] || fail udc; done
[ ! -d /sys/devices/platform/soc/1d84000.ufshc ] && [ ! -e /dev/sda ] || fail disk
[ "$(cat /sys/module/ufshcd_core/parameters/houji_overlay)" = N ] || fail overlay
timeout -s KILL 5 sh /houji/guard-storage.sh 2>guard
[ "$?" = 1 ] && grep -Fxq 'HOUJI-STORAGE: STOP overlay' guard || fail guard
HOUJI_NATIVE_REPORT=1 sh /houji/sde-handoff.sh 2>sde
[ "$?" = 1 ] && grep -q 'FAILED board rc=1' sde || fail sde
sh /houji/graphics-ready.sh --before-init 2>gpu
[ "$?" = 1 ] && grep -q 'FAILED board rc=1' gpu || fail gpu
timeout -s KILL 12 sh /houji/observe.sh >observe && grep -Fxq 'HOUJI-OBSERVE: counters=unknown' observe || fail observe
timeout -s KILL 12 sh /houji/touch-passive.sh >touch && grep -q 'c0=unknown native_11=unknown errors=unknown' touch || fail touch
echo CHILDREN_OK
echo 'HOUJI-NATIVE: display-failed' >events
sh /houji/report.sh
[ "$?" = 1 ] && [ -s status.img ] && grep -q '^stage=display-failed' report || fail report
mount -t vfat -o loop,ro,nosuid,nodev,noexec status.img fat || fail loop
cmp -s fat/status.txt report && umount fat || fail readback
echo READBACK_OK
poweroff -f
"""


# Only the synthetic receiving init in a QEMU guest uses this code. Recreate
# /dev on a fresh tmpfs to ensure no reliance on an old devtmpfs mount.
RECEIVER = r"""
set -eu
mount -t sysfs sysfs /sys
grep -q linux,dummy-virt /sys/firmware/devicetree/base/compatible
grep -q QEMU /sys/block/sda/device/vendor
mount -t proc proc /proc
mount -t tmpfs tmpfs /dev
[ ! -e /dev/.houji-state ] && [ ! -e /dev/.houji-storage ] || exit 1
p=/sys/module/ufshcd_core/parameters
[ "$(cat "$p/houji_overlay")" = Y ] && [ "$(cat "$p/houji_blocked_writes")" = 0 ] || exit 1
printf '0:4608:8192\n0:256:4096\n' | cmp -s - "$p/houji_blank"
for n in 1 2; do
    IFS=: read -r major minor < "/sys/class/block/sda$n/dev"
    mknod "/dev/test$n" b "$major" "$minor"
    dd if="/dev/test$n" bs=4096 count=1 status=none | cmp -s - /fixtures/zero
done
echo FRESH_DEV_MASKS_OK
if [ -x /fixture-listed ]; then
    /fixture-listed
else
    base=/lib/modules/$(uname -r)
    while IFS= read -r name; do
        insmod "$base/$name"
    done < "$base/modules.load"
fi
[ -d /sys/module/zsmalloc ] && [ -d /sys/module/zram ] && [ -e /sys/block/zram0/dev ] || exit 1
echo FRESH_DEV_MODULES_OK
"""


def joint(args, files, mode):
    # Take the existing synthetic board/console/volume/guard setup before
    # serialization. The hook is scoped to this test's runpy dictionary.
    release = (args.kernel.parent / "release.txt").read_text().strip()
    with patch.dict(start["common"], archive=lambda entries, *, executables: (entries, executables)):
        entries, executables = start["guest"](files["houji/bin/busybox"], files["houji/start"],
                                               files["houji/volume"], args.test_volume.read_bytes(),
                                               release, "normal")
    for name, data in files.items():
        if name not in ("houji/prepare.sh", "houji/guard-storage.sh"):
            entries[name] = data
    prep = entries["houji/prepare.sh"]
    assert prep.count("/fixtures/ufs") == 1
    entries["houji/prepare.sh"] = prep.replace("/fixtures/ufs", "/sys/module/ufshcd_core/parameters")
    entries["houji/guard-storage.sh"] = storage["guard"](mode)
    entries["fixtures/zero"] = bytes(storage["SECTOR"])
    assert entries["init"].count('echo "STUB_INIT_OK"') == 1
    entries["init"] = entries["init"].replace('echo "STUB_INIT_OK"', RECEIVER + 'echo "STUB_INIT_OK"')
    for key in list(entries):
        if key.startswith("fixtures/ufs/"):
            del entries[key]
    # Reuse only hardware fixtures. Keep flags, PATH, timeout wrappers and
    # observation/report paths from the production scripts.
    for name, fixture, source in (
        ("sde-handoff", common["fixture"]("normal", common["device_tree"](args.dtb)), common["mock_script"]()),
        ("graphics-ready", graphics["fixture"]("normal", graphics["tree"](args.dtb), True), graphics["mock"]()),
    ):
        if name == "graphics-ready" and mode == "gpu":
            # The real script sees the virtual machine and rejects the board.
            continue
        directory = "fixtures/" + name
        for key, data in fixture.items():
            full = directory + "/" + key
            for m in re.finditer("/", full):
                entries.setdefault(full[:m.start()], None)
            entries[full] = data
        # Only the test helpers use this absolute path.
        source = source.replace("/bin/usleep", "/houji/bin/usleep")
        entries["houji/" + name + ".sh"] = "cd /" + directory + " || exit 2\ncase_id=normal\n" + source
    if mode != "normal":
        # Check the actual failed-report output before the real PID 1 holds.
        script = entries["houji/prepare.sh"]
        call = "sh /houji/report.sh"
        assert script.count(call) == 1
        confirm = r"""
    [ "$?" = 1 ] && [ -s "$state/status.img" ] &&
    grep -q '^stage=gpu-failed' "$state/report" &&
    grep -q '^counters=unknown' "$state/report" &&
    grep -q '^passive bound=' "$state/report" && echo RAM_REPORT_OK >/dev/console"""
        if mode != "gpu":
            confirm = r"""
    [ "$?" = 1 ] && [ -s "$state/status.img" ] &&
    grep -q '^stage=storage-failed' "$state/report" &&
    ! grep -q '^stage=protected' "$state/report" && echo RAM_REPORT_OK >/dev/console"""
        entries["houji/prepare.sh"] = script.replace(call, call + confirm)
    assert not any(key.startswith(("bin/", "system/bin/", "usr/bin/")) for key in entries)
    assert set(executables) == set(fragment["executables"]) | {"init", "houji/test-volume"}
    if getattr(args, "client", None):
        entries["fixture-listed"] = args.client
        executables = (*executables, "fixture-listed")
    return start["add_bootconfig"](common["archive"](entries, executables=executables), "normal")


def run(args, name, rd, expected, *, hold=False, entry="/houji/start", disk=None, observed_prefix=None,
        missing=None, display_pool=False, cpu="max"):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / "rd").write_bytes(rd)
        output = path / "output"
        cmd = [args.qemu.resolve(), "-no-user-config", "-nodefaults", "-display", "none", "-monitor", "none",
               "-nic", "none", "-serial", "stdio", "-no-reboot", "-accel", "tcg", "-machine", "virt,gic-version=3",
               "-cpu", cpu, "-smp", "2", "-m", "2G", "-kernel", args.kernel.resolve(), "-initrd", "rd",
               "-append", "console=ttyAMA0 rdinit=" + entry + " panic=-1 bootconfig loglevel=3"]
        if display_pool:
            if disk:
                raise ValueError("separate storage and display fixtures")
            prepare = runpy.run_path(str(HERE.parents[1]/"houji-7.3/ci/display-pool.py"))["prepare"]
            dump = cmd[:cmd.index("-kernel")]
            dump[dump.index("-machine") + 1] += ",dumpdtb=virt.dtb"
            subprocess.run(dump, cwd=tmp, check=True, timeout=20, stdin=subprocess.DEVNULL)
            prepare(path/"virt.dtb", path/"pool.dtb")
            cmd.extend(["-dtb", "pool.dtb"])
        if disk:
            image = path / "disk"
            storage["disk"](image, disk)
            before = storage["digest"](image)
            if disk != "disabled":
                cmd[-1] += " ufshcd_core.houji_overlay=1"
            cmd.extend(["-device", "ufs,id=ufs0,serial=citest", "-drive", "file=disk,format=raw,if=none,id=d0",
                        "-device", "ufs-lu,drive=d0,bus=ufs0,lun=0"])
        env = dict(os.environ, TEMP=tmp, TMP=tmp, HOME=tmp, USERPROFILE=tmp, APPDATA=tmp, LOCALAPPDATA=tmp)
        with output.open("wb") as stream, subprocess.Popen(cmd, cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                stdout=stream, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as p:
            try:
                end = time.monotonic() + 60
                while p.poll() is None and time.monotonic() < end:
                    time.sleep(0.15)
                    if b"HOUJI-NATIVE: stopped" in output.read_bytes():
                        time.sleep(0.3)
                        break
                if hold:
                    assert p.poll() is None, (name, output.read_bytes()[-900:])
            finally:
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=10)
        log = output.read_text(errors="replace", encoding="utf8").replace("\r", "")
        if disk:
            assert storage["digest"](image) == before, name
            if disk not in ("normal", "gpu"):
                assert not re.search("HOUJI-NATIVE: (protected|display-registered|gpu-registered|ready)", log), name
    assert hold or p.returncode == 0, (name, log[-1000:])
    if missing:
        # Negative libmodprobe controls must identify exactly the expected path.
        diagnostic = "No such file or directory module " + Path(missing).stem + " can't be loaded; can't access " + missing
        assert log.splitlines().count(diagnostic) == 1, (name, log[-1000:])
        log = log.replace(diagnostic, "")
    assert not re.search(r'Kernel panic|WARNING:|BUG:|Oops:|not found|No such file|CLOSURE_FAIL|Unknown symbol|disagrees about version', log), (name, log[-1000:])
    assert ("STUB_INIT_OK" in log) == ("STUB_INIT_OK" in expected), (name, log[-1000:])
    if hold:
        assert "HOUJI-NATIVE: handoff" not in log, (name, log[-1000:])
    markers = [line for line in log.splitlines() if line in expected or
               (observed_prefix and line.startswith(observed_prefix))]
    if markers != expected:
        index = next((i for i, (got, want) in enumerate(zip(markers, expected)) if got != want),
                     min(len(markers), len(expected)))
        details = [line for line in log.splitlines() if line.startswith(("AOSP17 ", "RC=", "GUEST_RC="))]
        raise AssertionError((name, index, markers[index:index+3], expected[index:index+3], details, log[-400:]))
    print("PASS", name, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("kernel", "ramdisk", "module-tree", "starter", "volume", "test-volume", "dtb"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    args = p.parse_args()
    if not args.qemu:
        p.error("QEMU missing")
    fragment["validate"](args.kernel)
    files = fragment["inputs"](args.kernel.parent, args.module_tree, args.ramdisk, args.starter, args.volume)
    raw = fragment["build_fragment"](files)
    assert [x for x in files if x.startswith("houji/bin/")] == ["houji/bin/busybox"]
    assert not any(key.startswith(("bin/", "system/bin/", "usr/bin/")) for key in files)
    run(args, "unmodified fragment on foreign board", gzip.compress(raw, compresslevel=1),
        ["HOUJI-NATIVE: preparing", "HOUJI-NATIVE: stopped"], hold=True)
    extra = gzip.decompress(common["archive"]({"closure": SMOKE}, executables=("closure",)))
    run(args, "applets, child paths and FAT", gzip.compress(extra + raw, compresslevel=1),
        ["APPLETS_OK", "CHILDREN_OK", "READBACK_OK"], entry="/closure")
    run(args, "joined handoff", joint(args, files, "normal"),
        ["HOUJI-NATIVE: preparing", "HOUJI-NATIVE: protected", "HOUJI-NATIVE: display-registered", "HOUJI-NATIVE: gpu-registered",
         "HOUJI-NATIVE: HOUJI-OBSERVE: rm=unknown aux=unknown client=unknown",
         "HOUJI-NATIVE: HOUJI-OBSERVE: buffer=unknown owner=unknown invoke=unknown invoke_class=unknown",
         "HOUJI-NATIVE: HOUJI-OBSERVE: counters=unknown", "HOUJI-NATIVE: ready", "HOUJI-NATIVE: handoff",
         "FRESH_DEV_MASKS_OK", "FRESH_DEV_MODULES_OK", "STUB_INIT_OK"], disk="normal")
    run(args, "joined failure report", joint(args, files, "gpu"),
        ["HOUJI-NATIVE: display-registered", "HOUJI-NATIVE: gpu-failed", "RAM_REPORT_OK", "HOUJI-NATIVE: stopped"],
        hold=True, disk="gpu")
    for mode in ("disabled", "duplicate", "wrong_bus", "short_read"):
        run(args, "joined storage stop " + mode, joint(args, files, mode),
            ["HOUJI-NATIVE: storage-failed", "RAM_REPORT_OK", "HOUJI-NATIVE: stopped"], hold=True, disk=mode)


if __name__ == "__main__":
    main()
