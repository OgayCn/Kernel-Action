#!/usr/bin/env python3
"""File-only DISPLAY-DIAG replay. Scenarios from OgayCn, Kernel-Action #9.

Load both sets of production shell functions. Relocate paths below a fresh
temporary directory and replace device operations; no mounts or root required.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parents[1]
SH = (Path(os.environ["ProgramFiles"]) / "Git/bin/bash.exe"
      if os.name == "nt" else shutil.which("sh"))


def load(path):
    code = path.read_text(encoding="utf-8")
    code = re.sub(r"(?<![\w.])/(tmp|sys|dev|proc|run|mnt|houji|config)\b", r"./\1", code)
    return code.replace("mkfs.vfat", "mkfs_vfat")


SCRIPTS = load(HERE / "initramfs/export.sh") + load(HERE.parent / "houji-7.3-sde/diag/display.sh")
STUBS = r'''
sleep() { :; }; screen() { :; }; usb_start() { :; }
dd() { for opt in "$@"; do case $opt in of=./tmp/*.img) echo image >"${opt#of=}";; esac; done; }
mkfs_vfat() { :; }; umount() { :; }
mount() {
    case "$6" in ./mnt|./tmp/m) rm -f "$6"/state-*.txt;; *) exit 91;; esac
}
dmesg() { echo "serialno=hidden"; }; report() { cat "$G"; dmesg; }
limited() { shift; "$@"; }
g=./config/usb_gadget/houji; mode=; n=40; seen=0; refreshed=; reader=
gpu_boot
'''
RECORD = {"sys/fs/pstore/console-ramoops-0": "HOUJI-SDE unbinding\n"}
MDSS = "sys/bus/platform/drivers/msm-mdss/ae00000.display-subsystem"
TARGET = {MDSS + "/ae01000.display-controller/drm/card0": "", "dev/dri/card0": ""}
OTHER = {"dev/dri/card1": ""}
VT = "sys/class/vtconsole/vtcon0/"
count = 0


def check(name, script, expected, files=None):
    global count
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for d in ["dev/input", "mnt", "tmp", "sys/fs/pstore", "proc/sys/kernel", "config/usb_gadget/houji"]:
            (root / d).mkdir(parents=True)
        data = {"sys/class/udc/u/state": "configured\n", "proc/uptime": "0 0\n", **(files or {})}
        for path, text in data.items():
            p = root / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(text.encode())
        (root / "case.sh").write_bytes((SCRIPTS + STUBS + script).encode())
        r = subprocess.run([SH, "case.sh"], cwd=root, capture_output=True, timeout=30,
                           encoding="utf-8", env={**os.environ, "BASH_ENV": "", "LC_ALL": "C"})
        missing = [s for s in expected if s not in r.stdout]
        if r.returncode or r.stderr or missing:
            raise AssertionError((name, r.returncode, missing, r.stdout, r.stderr))
        count += 1
        print("PASS", name)


check("RD_PTR completion, telemetry loss, failure hold and timeout", r'''
begin="HOUJI-SDE: starting kmstest RD_PTR v1"
last="HOUJI-RD: enc=33 n=240 base=239 wr=239 end=240 us=77 waits=35 max_us=4300 timeouts=0"
samples() {
    echo "$begin"
    for frame in 1 2 3 4 60 120 180; do
        echo "[ 11.22] HOUJI-RD: enc=33 n=$frame base=$((frame-1)) wr=$frame end=$frame us=0 waits=$((frame/60)) max_us=$((frame/60)) timeouts=0"
    done
}
dmesg() { cat tmp/current; }
mark() { echo "$*"; }
hang() { echo "hung $*"; stuck=1; }
kill() {
    test "$2" = 17 || exit 2
    case "$1" in -0) test "$alive" = yes;; -9) alive=no;; *) exit 3;; esac
}
alive=yes; stuck=
echo "KMS-TEST: PASSED: DRM events only." > tmp/kms.txt
{ echo "HOUJI-RD: timeout previous"; samples; echo "$last"; } > tmp/current
display_wait_kms 17 || exit 4
for extra in "HOUJI-RD: timeout" "HOUJI-FLIP: vblank get failed" "$last" "$begin" \
             "HOUJI-RD: enc=33 n=180 base=0 wr=0 end=0 us=0 waits=2 max_us=3300 timeouts=1"; do
    { samples; printf '%s\n' "$extra" "$last"; } > tmp/current
    display_wait_kms 17 && exit 5
done
for missing in "$last" "$begin" ""; do
    echo "$missing" >tmp/current; display_wait_kms 17 && exit 6
done
{ samples; echo "$last"; } > tmp/current
alive=no
display_wait_kms 17 && exit 7
alive=yes
echo "KMS-TEST: HOLD after cadence FAILED" > tmp/kms.txt
display_wait_kms 17 && exit 8
test -z "$stuck" && test "$alive" = yes || exit 9
: > tmp/kms.txt
display_wait_kms 17 && exit 10
test "$stuck" = 1 && test "$alive" = no
''', ["RD_PTR evidence missing or timeout FAILED", "hung kmstest"])

for fault in (0, 1):
    check(f"queued-key-{fault}", '''
usb_start() {
    test -s sys/fs/pstore/console-ramoops-0 && test -s mnt/pstore/console-ramoops-0.txt &&
        echo "$n $gpu source+copy"
}
while [ "$n" -le 48 ]; do disk_tick; n=$((n+1)); done
test ! -e tmp/key
''', ["40 review source+copy", "48 review source+copy"], {**RECORD, **({"tmp/key": ""} if fault else {})})

    broken = '''redact() { read -r t; [ "$t" != 'HOUJI-SDE unbinding' ] || return 1; echo "$t"; }
''' if fault else ""
    check(f"copy-failure-{fault}", broken + '''
publish_disk; rc=$?
test -s sys/fs/pstore/console-ramoops-0 || exit 1
echo "rc=$rc mode=[$mode] state=$gpu"
''', [f"rc={fault} mode=[{'' if fault else 'disk'}] state=review"], RECORD)

    check(f"usb-rebind-{fault}", f"fail={fault}\n" + '''
gpu=done; mode=disk; n=47; seen=7; calls=0; online=1
make_disk() { :; }
usb_start() { online=0; calls=$((calls+1)); [ "$fail:$calls" != 1:1 ] || return 1; online=1; }
while [ "$n" -lt 67 ]; do
    disk_tick
    [ "$online" = 1 ] || [ -z "$mode$refreshed" ] || exit 1
    n=$((n+1))
done
echo "$calls $mode $refreshed $online"
''', [f"{1+fault} disk 1 1"])

    check(f"late-input-{fault}", f"late={fault}\n" + '''
volume_up() { echo "$mode" >>tmp/reader; return 1; }; make_disk() { :; }
attach() { mkdir -p sys/class/input/event7/device; echo gpio-keys >sys/class/input/event7/device/name; : >dev/input/event7; }
[ "$late" = 1 ] || attach
n=39; disk_tick; wait; test ! -e tmp/reader || exit 1
n=40; disk_tick; wait
[ "$late" = 0 ] || attach
n=41; disk_tick; wait; cat tmp/reader
n=42; disk_tick; wait; test "$(grep -c disk tmp/reader)" -ge 2
''', ["disk"])

check("unlock-after-refresh", '''
n=71; refreshed=1; publish_disk || exit 1
test -f mnt/state-review.txt || exit 1
: >tmp/key; disk_tick
echo "$gpu $mode $(ls mnt/state-*.txt)"
test -s sys/fs/pstore/console-ramoops-0 && test -s mnt/pstore/console-ramoops-0.txt
''', ["ready disk mnt/state-ready.txt"], RECORD)

for name, cards, msg, rc in [
    ("target-only", TARGET, "released the hardware", 0),
    ("unrelated-only", OTHER, "is not bound to msm-mdss", 1),
    ("two-cards", {**TARGET, **OTHER}, "released the hardware", 0),
    ("wrong-parent", {MDSS + "/other/drm/card1": "", **OTHER}, "did not start", 1),
]:
    check(name, '''
kill() {
    if [ -d sys/bus/platform/drivers/msm-mdss/ae00000.display-subsystem ]; then
        mv sys/bus/platform/drivers/msm-mdss/ae00000.display-subsystem tmp/detached
        rm -f dev/dri/card0
    fi
    return 1
}
release_display; rc=$?; cat "$G"; echo "rc=$rc vt=$(cat sys/class/vtconsole/vtcon0/bind)"
''', [msg, f"rc={rc} vt={rc}"], {**cards, VT + "name": "frame buffer\n", VT + "bind": "1\n"})

for case, reason in [
    ("no_card", "upstream display driver did not start"),
    ("bound", "still bound"),
    ("unbind_timeout", "unbinding HANGS"),
    ("insmod_fail", "insmod returned 1"),
    ("wrong_vendor", "no vendor display device appeared"),
]:
    files = {VT + "name": "dummy\n", "sys/kernel/debug/devices_deferred": "",
             **({MDSS + "/no-card": ""} if case == "no_card" else TARGET), **OTHER}
    inserted = int(case in ("insmod_fail", "wrong_vendor"))
    mount = "tmp/m" if case == "unbind_timeout" else "mnt"
    check(case, f"testcase={case}; output={mount}\n" + '''
state() { echo "binding snapshot" >>"$G"; }
kill() { [ "$testcase" = unbind_timeout ]; }
insmod() { echo invoked >tmp/insert; [ "$testcase" = wrong_vendor ]; }
case $testcase in insmod_fail|wrong_vendor) release_display() { return 0; };; esac
gpu_key >tmp/keylog; wait; cat "$G"
insert=0; [ -f tmp/insert ] && insert=1; echo "$gpu $mode $insert"
grep -q 'binding snapshot' "$output/report.txt" && grep -q 'state: done' "$output/state-done.txt"
''', [reason, "display test FAILED", f"done disk {inserted}"], files)

check("zero-byte-redaction", '''
redact() { read -r t; [ "$t" = "HOUJI-SDE unbinding" ] || echo "$t"; }
publish_disk && exit 1
test -z "$mode" && test -s sys/fs/pstore/console-ramoops-0
''', [], RECORD)

check("partial-fat-write", '''
cp() { case $2 in */pstore/*) : >"$2";; *) command cp "$@";; esac; }
publish_disk && exit 1
test -z "$mode" && test -s sys/fs/pstore/console-ramoops-0
''', [], RECORD)

check("snapshot-on-small-disk", '''
publish_disk || exit 1
rm sys/fs/pstore/console-ramoops-0
gpu=done; hung=1; display_disk || exit 1
grep -q 'serialno=REDACTED' tmp/m/pstore/console-ramoops-0.txt &&
    grep -q 'state: done' tmp/m/state-done.txt &&
    grep -q 'serialno=REDACTED' tmp/m/report.txt
''', [], {"sys/fs/pstore/console-ramoops-0": "HOUJI-SDE serialno=hidden\n"})

check("full-report-timeout", '''
limited() { shift; [ "$1" != full_disk ] || return 124; "$@"; }
gpu=done; display_disk || exit 1
grep -q 'the full report HANGS' tmp/m/report.txt && grep -q 'state: done' tmp/m/state-done.txt
''', [])

check("base-diag-no-state", '''
gpu=; publish_disk || exit 1
test -s mnt/report.txt && test ! -f mnt/state-.txt
: >tmp/key; disk_tick; test "$mode" = serial || exit 1
: >tmp/key; disk_tick; test "$mode" = disk
''', [])

# The Actions check requires an exact line ending. Keep the real return code,
# including unexpected success and multi-digit errors, and isolate QEMU's env.
for rc in (0, 1, 11):
    check(f"qemu-kms-status-{rc}", '''
model=linux,dummy-virt
unset HOUJI_QEMU_STDOUT_ONLY
insmod() { echo 'No such device' >&2; return 1; }
state() { :; }
mkdir -p "$H"
cat >"$H/kmstest" <<'END'
#!/bin/sh
[ "$HOUJI_QEMU_STDOUT_ONLY" = 1 ] || exit 88
echo "KMS-TEST: no msm_drm device FAILED"
exit ''' + str(rc) + '''
END
chmod +x "$H/kmstest"
gpu_selftest >tmp/serial
cat tmp/serial
test -z "$HOUJI_QEMU_STDOUT_ONLY" || exit 1
grep -qx "HOUJI-INIT: sde kmstest without a display returns ''' + str(rc) + '''" tmp/serial
''', ["KMS-TEST: no msm_drm device FAILED", "HOUJI-INIT: gpu marks ok"])

print(count, "diagnostic replay cases passed.")
