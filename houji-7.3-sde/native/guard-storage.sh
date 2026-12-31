#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Only GPT geometry is consulted before BOTH masks are installed and read back.
# Caller must stop the boot on error. No retries after the first parameter write.
set -u
export PATH=/houji/bin:/bin LC_ALL=C
umask 077
p=/sys/module/ufshcd_core/parameters
work=/dev/.houji-storage
stop() { echo "HOUJI-STORAGE: STOP $1" >&2; exit 1; }
decimal() { case "$1" in ''|0*|*[!0-9]*) return 1;; esac; [ "${#1}" -le 13 ]; }
protected() {
    [ "$(cat "$p/houji_overlay")" = Y ] &&
    [ "$(cat "$p/houji_overlay_used_mb")" = 0 ] &&
    [ "$(cat "$p/houji_blocked_writes")" = 0 ]
}
scan() {
    local u b
    data= meta=
    for u in /sys/class/block/sd*/uevent; do
        [ -r "$u" ] || continue
        b=${u%/uevent}
        [ -f "$b/partition" ] || continue
        if grep -qx 'PARTNAME=userdata' "$u"; then
            [ -z "$data" ] || stop duplicate
            data=$b
        elif grep -qx 'PARTNAME=metadata' "$u"; then
            [ -z "$meta" ] || stop duplicate
            meta=$b
        fi
    done
    [ -n "$data" ] && [ -n "$meta" ]
}
geometry() {
    local path parent device bus lun host start count total b major minor
    path=$(readlink -f "$1") || return 1
    parent=${path%/*}
    b=/dev/${path##*/}
    device=$(readlink -f "$parent/device") || return 1
    case "$device" in /sys/devices/platform/soc/1d84000.ufshc/host*/target*/*) ;; *) return 1;; esac
    [ "$(readlink -f "${device%/host*}/subsystem")" = /sys/bus/platform ] || return 1
    [ "$parent" = "$device/block/${parent##*/}" ] || return 1
    bus=${device##*/}
    host=${bus%%:*}
    lun=${bus##*:}
    case "$host" in ''|*[!0-9]*) return 1;; esac
    case "$lun" in [0-7]) ;; *) return 1;; esac
    [ "$bus" = "$host:0:0:$lun" ] &&
        [ "$(cat "/sys/class/scsi_host/host$host/proc_name")" = ufshcd ] &&
        [ "$(cat "$parent/queue/logical_block_size")" = 4096 ] &&
        [ -b "$b" ] && IFS=: read -r major minor < "$path/dev" &&
        [ "$(stat -c '%t:%T' "$b")" = "$(printf '%x:%x' "$major" "$minor")" ] || return 1
    start=$(cat "$path/start") && count=$(cat "$path/size") && total=$(cat "$parent/size") || return 1
    decimal "$start" && decimal "$count" && decimal "$total" &&
        [ "$((start % 8 + count % 8 + total % 8))" = 0 ] &&
        [ "$count" -ge 16384 ] && [ "$((start + count))" -le "$total" ] || return 1
    printf '%s:%s:%s\n' "$lun" "$((start / 8))" "$((count / 8))"
}
sample() {
    local node=/dev/${1##*/} count=${2##*:} off
    # An early EOF differs from /dev/zero. Never save sampled bytes,
    # including on an unexpected mask failure.
    for off in 0 1024 "$((count - 256))"; do
        dd if="$node" bs=4096 skip="$off" count=256 2>/dev/null |
            cmp -s -n 1048576 - /dev/zero || return 1
    done
}
[ "$#" = 0 ] && mkdir "$work" 2>/dev/null || stop arguments
protected || stop overlay
cat "$p/houji_blank" > "$work/initial" && [ ! -s "$work/initial" ] || stop previous
i=0
until scan; do
    [ "$i" -lt 20 ] && sleep 1 || stop missing
    i=$((i+1))
done
a=$(geometry "$data") && b=$(geometry "$meta") || stop geometry
# The same LUN may contain both partitions, but their extents must be disjoint.
if [ "${a%%:*}" = "${b%%:*}" ]; then
    x=${a#*:}; x=${x%:*}; y=${b#*:}; y=${y%:*}
    [ "$((x + ${a##*:}))" -le "$y" ] || [ "$((y + ${b##*:}))" -le "$x" ] || stop overlap
fi
printf '%s\n%s\n' "$a" "$b" > "$work/expected" &&
    printf '%s\n' "$a" > "$p/houji_blank" &&
    printf '%s\n' "$b" > "$p/houji_blank" &&
    cmp -s "$work/expected" "$p/houji_blank" || stop mask
echo 3 > /proc/sys/vm/drop_caches || stop cache
scan && [ "$(geometry "$data")" = "$a" ] && [ "$(geometry "$meta")" = "$b" ] &&
    protected && cmp -s "$work/expected" "$p/houji_blank" || stop changed
sample "$data" "$a" && sample "$meta" "$b" && protected || stop samples
echo "HOUJI-STORAGE: READY masks=2 samples=6"
