#!/houji/bin/busybox sh
# SPDX-License-Identifier: GPL-2.0-only
# One child of the temporary PID 1. Success means it is safe for PID 1 to
# remove our mounts and exec the unmodified first-stage init.
set -u
export PATH=/houji/bin LC_ALL=C
umask 077
bb=/houji/bin/busybox
"$bb" --install -s /houji/bin || exit 1
[ "$#" = 0 ] && [ "$PPID" = 1 ] || exit 1
exec </dev/null >/dev/null 2>&1
pstore=/sys/fs/pstore
state=/dev/.houji-state
mkdir "$state" || exit 1

note() {
    # All callers pass fixed stage labels or an enumerated observation.
    printf 'HOUJI-NATIVE: %s\n' "$1" >> "$state/events" || return 1
    printf '<5>HOUJI-NATIVE: %s\n' "$1" > /dev/kmsg || return 1
    printf 'HOUJI-NATIVE: %s\n' "$1" > /dev/pmsg0
}

observe() {
    local name row
    for name in observe touch-passive; do
        if timeout -s KILL 12 sh "/houji/$name.sh" > "$state/$name"; then
            while IFS= read -r row; do
                case "$row" in HOUJI-OBSERVE:*|HOUJI-TOUCH:*) note "$row" || :;; esac
            done < "$state/$name"
        else
            note "$name-unavailable" || :
        fi
    done
}

stop() {
    note "$1" || :
    # No rebinding, retry, or attempt to run Android after a failure.
    [ ! -f /houji/report.sh ] || sh /houji/report.sh
    exit 1
}

previous() {
    local f
    for f in "$pstore"/*; do
        [ -f "$f" ] || continue
        case "$f" in
            */dmesg-*) stop prior-dmesg;;
            */console-*|*/pmsg-*)
                # pmsg can have a binary header. Consume the entire stream
                # to distinguish a partial read from absence of a marker.
                (set -o pipefail
                 tr '\000' '\n' < "$f" | awk '
                    index($0, "HOUJI-NATIVE: attempt") {hit=1}
                    END {if (hit) print "attempt"}' > "$state/prior"
                ) || stop prior-unreadable
                [ ! -s "$state/prior" ] || stop prior-attempt;;
        esac
    done
    return 0
}

board() {
    printf 'Xiaomi 14\000' | cmp -s - /sys/firmware/devicetree/base/model &&
        printf 'xiaomi,houji\000qcom,sm8650\000' | cmp -s - /sys/firmware/devicetree/base/compatible &&
        [ -c /dev/pmsg0 ] && [ -c /dev/kmsg ] &&
        [ -d /sys/module/ufshcd_core ] && [ -d /sys/module/ramoops ]
}

android() {
    local rel path
    rel=$(uname -r) || return 1
    case "$rel" in 7.3.6-android18-houji-*) ;; *) return 1;; esac
    [ -x /init ] && [ -f /init ] && [ ! -L /init ] &&
        [ -f /first_stage_ramdisk/fstab.qcom ] && [ -s /first_stage_ramdisk/fstab.qcom ] &&
        [ ! -L /first_stage_ramdisk ] && [ ! -L /first_stage_ramdisk/fstab.qcom ] &&
        [ -s "/lib/modules/$rel/modules.load" ] &&
        [ -s "/lib/modules/$rel/modules.dep" ] &&
        [ -s /houji/msm_drm.ko ] && [ -s /houji/msm_kgsl.ko ] &&
        [ -r /proc/bootconfig ] && [ -r /proc/cmdline ] || return 1
    # Android 17 libfstab: InRecovery() and every qcom candidate preceding
    # /first_stage_ramdisk/fstab.qcom in GetFstabPath().
    for path in /system/bin/recovery /sbin/recovery /odm/etc/fstab.qcom /vendor/etc/fstab.qcom \
                /system/etc/fstab.qcom /first_stage_ramdisk/system/etc/fstab.qcom /fstab.qcom; do
        [ ! -e "$path" ] && [ ! -L "$path" ] || return 1
    done
    # Fifteen first-stage rows use slotselect. libfstab needs a non-empty
    # suffix but will append arbitrary text. Do not infer a slot from defaults.
    awk '
    FILENAME=="/proc/cmdline" {
        for (i=1; i<=NF; i++) {
            if ($i ~ /^androidboot[.]hardware=/ && $i!="androidboot.hardware=qcom") bad=1
            if ($i ~ /^androidboot[.]boot_devices=/ && $i!="androidboot.boot_devices=soc/1d84000.ufshc") bad=1
            if ($i ~ /^androidboot[.]bootdevice=/ && $i!="androidboot.bootdevice=1d84000.ufshc") bad=1
            if ($i ~ /^androidboot[.]mode=/ && $i!="androidboot.mode=normal") bad=1
            if ($i ~ /^androidboot[.]force_normal_boot=/ && $i!="androidboot.force_normal_boot=0") bad=1
            if ($i ~ /^androidboot[.]fstab_suffix=/ && $i!="androidboot.fstab_suffix=qcom") bad=1
            if ($i ~ /^androidboot[.]slot_suffix=/) {
                if (++cmdslot>1 || $i !~ /^androidboot[.]slot_suffix=_[ab]$/) bad=1
                cmdval=substr($i,length($i)-1)
            }
        }
        next
    }
        $1=="androidboot.slot_suffix" {
            if (++slot>1 || $2!="=" || NF!=3 || $3 !~ /^"_[ab]"$/) bad=1
            if (cmdslot && cmdval!=substr($3,2,2)) bad=1
        }
        $1=="androidboot.bootdevice" {if (++aliasdev>1 || $2!="=" || $3!="\"1d84000.ufshc\"" || NF!=3) bad=1}
        $1=="androidboot.hardware" {hw++; if ($2!="=" || $3!="\"qcom\"" || NF!=3) bad=1}
        $1=="androidboot.fstab_suffix" {suffix++; if ($2!="=" || $3!="\"qcom\"" || NF!=3) bad=1}
        $1=="androidboot.boot_devices" {dev++; if ($2!="=" || $3!="\"soc/1d84000.ufshc\"" || NF!=3) bad=1}
        $1=="androidboot.mode" {mode++; if ($2!="=" || $3!="\"normal\"" || NF!=3) bad=1}
        $1=="androidboot.force_normal_boot" {force++; if ($2!="=" || $3!="\"0\"" || NF!=3) bad=1}
        END {exit (bad || !(slot || cmdslot) || dev!=1 || hw!=1 || suffix>1 || mode>1 || force>1)}
    ' /proc/cmdline /proc/bootconfig
}

console_ready() {
    local v name
    [ -c /dev/tty1 ] && [ -r /sys/class/graphics/fb0/name ] &&
        [ "$(cat /sys/class/graphics/fb0/name)" = msmdrmfb ] || return 1
    for v in /sys/class/vtconsole/vtcon*; do
        [ -d "$v" ] || continue
        IFS= read -r name < "$v/name" || return 1
        case "$name" in *"frame buffer"*) ;; *) continue;; esac
        [ "$(cat "$v/bind")" = 1 ] && return 0
    done
    return 1
}

find_key() {
    local item
    event=
    for item in /sys/class/input/event*; do
        [ -r "$item/device/name" ] && [ "$(cat "$item/device/name")" = gpio-keys ] || continue
        [ -z "$event" ] || return 1
        event=/dev/input/${item##*/}
    done
    [ -n "$event" ] && [ -c "$event" ]
}

# A tty alone does not mean that the screen can display the prompt.
# Both the framebuffer console and the key can finish probing late.
prompt() {
    local tries=0
    until console_ready && find_key; do
        [ "$tries" -lt 10 ] || return 1
        tries=$((tries+1))
        sleep 1 || return 1
    done
    printf '\033[2J\033[HHouji 7.3.6  |  Native display test\n\nVolume Up once to start Android.\nNo press: stop after 60s.\n' > /dev/tty1 || return 1
}

board || exit 1
previous
android || stop prerequisites
note prepared || exit 1
prompt || stop prompt-unavailable
# Only a fresh press and release can request Android. No background reader.
/houji/volume < "$event" || stop no-request
note attempt || exit 1
timeout -s KILL 45 sh /houji/guard-storage.sh || stop storage-failed
note protected || exit 1
if ! HOUJI_NATIVE_REPORT=1 sh /houji/sde-handoff.sh; then
    observe
    stop display-failed
fi
note display-registered || exit 1
if ! sh /houji/graphics-ready.sh --before-init; then
    observe
    stop gpu-failed
fi
note gpu-registered || exit 1
observe
# Check the gate again just before release. Never approve stale masks.
p=/sys/module/ufshcd_core/parameters
[ "$(cat "$p/houji_overlay")" = Y ] &&
    [ "$(cat "$p/houji_blocked_writes")" = 0 ] &&
    cmp -s /dev/.houji-storage/expected "$p/houji_blank" || stop storage-changed
note ready || exit 1
exit 0
