#!/houji/bin/busybox sh
# SPDX-License-Identifier: GPL-2.0-only
# Pre-init stop path only. Export one newly-created, read-only RAM disk.
# No shell service, no driver rebind, no phone partition or network access.
set -eu
umask 077
export PATH=/houji/bin LC_ALL=C
state=/dev/.houji-state
old=/sys/fs/pstore
image=$state/status.img
mnt=$state/fat
cfg=$state/config
g=$cfg/usb_gadget/houji-status
[ "$#" = 0 ] && [ -d "$state" ] && [ -f "$state/events" ] || exit 1
[ ! -e "$image" ] && mkdir "$mnt" "$cfg" || exit 1

# The record may originate in Android and can contain binary fields. Break
# those records up BEFORE applying the exact allowlist and bound the input.
summary() {
    for f in "$@"; do
        [ -f "$f" ] && [ ! -L "$f" ] || continue
        dd if="$f" bs=4096 count=512 2>/dev/null | tr -c '\012\040-\176' '\n'
    done | awk -f /houji/stages.awk
}

{
    echo 'Houji 7.3.6 / native display'
    echo 'Presence only. Missing markers are inconclusive.'
    echo '[current]'
    summary "$state/events"
    echo '[previous]'
    summary "$old"/pmsg-* "$old"/console-* "$old"/dmesg-*
} > "$state/summary"
grep -q '^stage=' "$state/summary"
[ "$(wc -c < "$state/summary")" -le 8192 ]
sed 's/$/\r/' "$state/summary" > "$state/report"
dd if=/dev/zero of="$image" bs=1M count=16 2>/dev/null
mkfs.vfat -n HOUJI73 "$image" >/dev/null
mount -t vfat -o loop,nosuid,nodev,noexec "$image" "$mnt"
cp "$state/report" "$mnt/status.txt" && cmp -s "$state/report" "$mnt/status.txt" || {
    umount "$mnt"
    exit 1
}
umount "$mnt"
mount -t vfat -o loop,ro,nosuid,nodev,noexec "$image" "$mnt"
cmp -s "$state/report" "$mnt/status.txt" || { umount "$mnt"; exit 1; }
umount "$mnt"

# No UDC means no export. Do not change roles or unplug an existing gadget.
set -- /sys/class/udc/*
[ "$#" = 1 ] && [ -d "$1" ] || exit 1
udc=${1##*/}
mount -t configfs -o nosuid,nodev,noexec configfs "$cfg"
[ -d "$cfg/usb_gadget" ] || exit 1
for other in "$cfg"/usb_gadget/*; do [ ! -d "$other" ] || exit 1; done
mkdir "$g"
mkdir -p "$g/strings/0x409" "$g/configs/c.1/strings/0x409"
echo 0x1d6b > "$g/idVendor"
echo 0x0173 > "$g/idProduct"
echo 0x0200 > "$g/bcdUSB"
echo high-speed > "$g/max_speed"
echo houji73 > "$g/strings/0x409/manufacturer"
echo 'Houji status' > "$g/strings/0x409/product"
echo 'HOUJI73REPORT' > "$g/strings/0x409/serialnumber"
echo 'Report' > "$g/configs/c.1/strings/0x409/configuration"
echo 250 > "$g/configs/c.1/MaxPower"
func=$g/functions/mass_storage.0
lun=$func/lun.0
mkdir "$func"
echo 1 > "$lun/ro"
echo 1 > "$lun/removable"
echo "$image" > "$lun/file"
[ "$(cat "$lun/ro")" = 1 ] && [ "$(cat "$lun/file")" = "$image" ] || exit 1
ln -s "$func" "$g/configs/c.1/"
echo "$udc" > "$g/UDC"
[ "$(cat "$g/UDC")" = "$udc" ] || exit 1
echo '<5>HOUJI-NATIVE: status-disk' > /dev/kmsg
