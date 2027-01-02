#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read back FAT and configure real mass-storage functions, without binding a UDC."""
from pathlib import Path
import runpy
import re

here = Path(__file__).resolve().parent
common = runpy.run_path(str(here / "test-handoff.py"))
graphics = "drm=registered panel=connected enabled=disabled gpu=registered gmu=bound heap=registered"
touch = "passive bound=yes input=yes c0=yes native_11=no errors=unknown"
wanted = """Houji 7.3.6 / native display
Presence only. Missing markers are inconclusive.
[current]
stage=prior-attempt
mention=gki-modprobe
mention=vendor-modprobe
mention=module-property
[previous]
stage=starter-unavailable
stage=prompt-unavailable
stage=attempt
stage=protected
""" + graphics + "\nrm=registered aux=present client=attached\nbuffer=node owner=attached invoke=unknown invoke_class=registered\ncounters=unknown\n" + touch + """
stage=handoff
mention=first-stage
mention=vendor-modprobe
loader=system-insmod-failed
loader=system-exit-zero
mention=gki-modprobe
loader=vendor-insmod-failed
loader=vendor-exit-nonzero
loader=post-fs-action
loader=wait-returned
mention=module-property
loader=vendor-exit-zero
loader=system-exit-nonzero
mention=composer
mention=direct-firmware-miss
kgsl-first-bringup=ok
kgsl-first-client=failed
n3 fb=32 changed=31 start=31 wr=30 done=30 valid=1 release=31 retire=30 flags=0
n3 fb=256 changed=205 start=254 wr=252 done=251 valid=0 release=0 retire=0 flags=28
mention=panic
"""
old = """NEVER_COPY
HOUJI-NATIVE: starter-unavailable
HOUJI-NATIVE: prompt-unavailable
HOUJI-NATIVE: attempt
HOUJI-NATIVE: protected
HOUJI-NATIVE: protected
HOUJI-NATIVE: stopped NEVER_COPY
HOUJI-NATIVE: HOUJI-OBSERVE: drm=registered NEVER_COPY
HOUJI-NATIVE: HOUJI-OBSERVE: """ + graphics + """
HOUJI-NATIVE: HOUJI-OBSERVE: rm=unknown aux=present client=attached
HOUJI-NATIVE: HOUJI-OBSERVE: rm=registered aux=unknown client=attached
HOUJI-NATIVE: HOUJI-OBSERVE: rm=registered aux=present client=attached NEVER_COPY
HOUJI-NATIVE: HOUJI-OBSERVE: rm=registered aux=present client=attached
HOUJI-NATIVE: HOUJI-OBSERVE: buffer=attached owner=ready invoke=attached invoke_class=registered
HOUJI-NATIVE: HOUJI-OBSERVE: buffer=attached owner=node invoke=unknown invoke_class=registered NEVER_COPY
HOUJI-NATIVE: HOUJI-OBSERVE: buffer=node owner=attached invoke=unknown invoke_class=registered
HOUJI-NATIVE: HOUJI-OBSERVE: counters=unknown
HOUJI-NATIVE: HOUJI-TOUCH: """ + touch + """
HOUJI-NATIVE: HOUJI-TOUCH: """ + touch + """ NEVER_COPY
[    8.3] HOUJI-NATIVE: handoff
init: init first stage started NEVER_COPY
init: starting service 'vendor.modprobe'
<4>[    3.012345][  T123] modprobe: Failed to insmod '/system_dlkm/lib/modules/7.3.6-x/kernel/NEVER_COPY.ko' with args '': NEVER_COPY
[    3.123456][    T1] init: Service 'gki.modprobe' (pid 112) exited with status 0 waiting took 0.012000 seconds
modprobe: Failed to insmod '/vendor/lib/modules/NEVER_COPY.ko' with args 'NEVER_COPY': NEVER_COPY
modprobe: Failed to insmod '/vendor_dlkm/lib/modules/NEVER_COPY.ko' with args '': NEVER_COPY
init: Service 'vendor.modprobe' (pid 214) exited with status 1 oneshot service took 0.100000 seconds in background
init: processing action (post-fs) from (/vendor/etc/init/hw/init.qti.kernel.rc:62)
init: Wait for property 'vendor.all.modules.ready=1' took 123ms
init: Service 'vendor.modprobe' (pid 512) exited with status 0
init: Service 'gki.modprobe' (pid 532) exited with status 255
init: starting service 'vendor.qti.hardware.display.composer'
Direct firmware load for gen70900_sqe.fw failed with error -2
[  23.0] HOUJI-KGSL: first bringup OK
HOUJI-KGSL: first client FAILED
HOUJI-KGSL: first client OK NEVER_COPY
HOUJI-KGSL: first bringup FAILED NEVER_COPY
"""
sample = "fb=32 changed=31 start=31 wr=30 done=30 valid=1 release=31 retire=30 flags=0"
for bad in (sample+" NEVER_COPY", sample.replace("fb=32", "fb=33"), sample.replace("changed=31", "changed=33"),
            sample.replace("start=31", "start=4294967296"), sample.replace("done=30", "done=030"),
            sample.replace("flags=0", "flags=32"), sample.replace("valid=1", "valid=0"),
            sample.replace("wr=30", "wr=NEVER_COPY")):
    old += "HOUJI-N3: " + bad + "\n"
old += "[   22.1] HOUJI-N3: " + sample + "\n"
old += "HOUJI-N3: " + sample.replace("wr=30", "wr=31") + "\n"
old += "HOUJI-N3: fb=256 changed=205 start=254 wr=252 done=251 valid=0 release=0 retire=0 flags=28\n"

def guest(binary, _):
    src = (here / "report.sh").read_text(encoding="utf8")
    # Keep all production checks except the absent QEMU UDC. Never connect a
    # physical host controller. Use the actual kernel's configfs and f_mass_storage.
    src = src.replace("old=/sys/fs/pstore", "old=/fixtures")
    head, tail = src.split('echo "$udc" > "$g/UDC"')
    assert 'cat "$g/UDC"' in tail
    mocked = head.replace("set -- /sys/class/udc/*", "set -- /fixtures")
    init = r"""#!/houji/bin/busybox sh
export PATH=/houji/bin
/houji/bin/busybox --install -s /houji/bin || exit 1
mount -t proc proc /proc && mount -t sysfs sys /sys &&
    mount -t devtmpfs dev /dev || exit 1
exec </dev/console >/dev/console 2>&1
set -eu
grep -q 'linux,dummy-virt' /sys/firmware/devicetree/base/compatible
s=/dev/.houji-state
mkdir "$s"
cat > "$s/events" <<'EOF'
HOUJI-NATIVE: prior-attempt
other: init: Service 'gki.modprobe' (pid 1) exited with status 0
init: Service 'gki.modprobe' (pid 1) exited with status 0 NEVER_COPY
init: Service 'gki.modprobe' (pid 1) exited with status 256
init: Service 'vendor.modprobe' (pid 0) exited with status 1
init: Service 'vendor.modprobe' (pid 22) exited with status 01
init: Service 'vendor.modprobe' (pid 22) exited with status
init: Wait for property 'vendor.all.modules.ready=1' took 12ms NEVER_COPY
init: processing action (post-fs) from (/vendor/etc/init/hw/init.qti.kernel.rc:63)
other: modprobe: Failed to insmod '/vendor/lib/modules/private.ko' with args '': NEVER_COPY
modprobe: Failed to insmod '/vendor/lib/modules/../private.ko' with args '': NEVER_COPY
modprobe: Failed to insmod '/system/lib/modules/private.ko' with args '': NEVER_COPY
modprobe: Failed to insmod '/system_dlkm/lib/modules/private.ko' with args '':
EOF
ln -s /untrusted /fixtures/dmesg-link
if sh /houji/report.sh; then exit 1; fi
echo NO_UDC_REFUSED
cmp /expected "$s/report"
mv "$s/status.img" "$s/old.img"
rmdir "$s/config" "$s/fat"
sh /houji/mock.sh
g=$s/config/usb_gadget/houji-status
lun=$g/functions/mass_storage.0/lun.0
[ "$(cat "$lun/ro")" = 1 ] && [ "$(cat "$lun/file")" = "$s/status.img" ] &&
    [ ! -s "$g/UDC" -o -z "$(cat "$g/UDC")" ] && [ -L "$g/configs/c.1/mass_storage.0" ] || exit 1
mkdir /dev/check
mount -t vfat -o loop,ro,nodev,nosuid,noexec "$s/status.img" /dev/check
[ "$(ls -A /dev/check)" = status.txt ]
cmp /expected /dev/check/status.txt
umount /dev/check
if sh /houji/mock.sh; then exit 1; fi
echo REPORT_PASS
poweroff -f
"""
    return common["archive"]({"dev": None, "dev/console": (5, 1), "dev/null": (1, 3), "sys": None, "proc": None,
            "houji": None, "houji/bin": None, "houji/bin/busybox": binary, "init": init,
            "houji/stages.awk": (here/"stages.awk").read_bytes(), "houji/report.sh": src, "houji/mock.sh": mocked,
            "fixtures": None, "fixtures/pmsg-ramoops-0": b"\x00\xfc"+old.encode(),
            "fixtures/dmesg-ramoops-0": "Kernel panic - not syncing: NEVER_COPY\n",
            "untrusted": "HOUJI-NATIVE: gpu-failed\n", "expected": wanted.replace("\n", "\r\n")},
            executables=("init", "houji/bin/busybox"))


def verify(log):
    assert "NO_UDC_REFUSED" in log and "REPORT_PASS" in log, log[:1100]
    assert not re.search("Kernel panic|Oops:|BUG:|WARNING:|NEVER_COPY", log), log[-800:]
    print("PASS fixed labels, binary/noisy input, FAT readback, RO mass storage, no UDC, duplicate refusal")


if __name__ == "__main__":
    common["run"](__doc__, guest, lambda _: None, verify, needs_dtb=False)
