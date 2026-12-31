#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Run exactly once. --before-init registers devices on devtmpfs, deferring
# firmware to Android. Without options the late lab test checks supply first.
# Do not open a graphics device or start/restart services here.
set -u
export PATH=/houji/bin:/bin:/system/bin
umask 077
sys=/sys
dev=/dev
res=/houji
vendor=/vendor/firmware
odm=/odm/firmware
vendor_odm=/vendor/odm/firmware
once=$dev/.houji-graphics
fwpath=$sys/module/firmware_class/parameters/path
fwconfig=/proc/sys/kernel/firmware_config
soc=$sys/firmware/devicetree/base/soc
drivers=$sys/bus/platform/drivers
mdp=$drivers/msm_drm/ae00000.qcom,mdss_mdp
gpu=$soc/qcom,kgsl-3d0@3d00000
gmu=$soc/qcom,gmu@3d68000

log() { echo "HOUJI-GRAPHICS: $*" >&2; }
fail() { log "FAILED $*"; exit 1; }
bounded() {
    local ticks=$(($1 * 10)) phase=$2 pid rc
    shift 2
    log "start $phase"
    "$@" &
    pid=$!
    while kill -0 "$pid" 2>/dev/null; do
        if [ "$ticks" -le 0 ]; then
            kill -9 "$pid" 2>/dev/null
            log "TIMEOUT $phase"
            exit 124
        fi
        sleep 0.1 || fail "timer $phase"
        ticks=$((ticks - 1))
    done
    wait "$pid" || { rc=$?; fail "$phase rc=$rc"; }
}

check_board() {
    [ -d "$soc" ] && [ ! -e "$soc@0" ] &&
    printf 'Xiaomi 14\000' | cmp -s "$soc/../model" - &&
    printf 'disabled\000' | cmp -s "$soc/gpu@3d00000/status" - &&
    printf 'disabled\000' | cmp -s "$soc/gmu@3d6a000/status" - &&
    printf 'qcom,adreno-gpu-gen7-9-1\000qcom,kgsl-3d0\000' | cmp -s "$gpu/compatible" - &&
    printf '\103\005\024\001' | cmp -s "$gpu/qcom,chipid" - &&
    printf 'qcom,gen7-gmu\000' | cmp -s "$gmu/compatible" - &&
    { [ ! -e "$gpu/status" ] || printf 'okay\000' | cmp -s "$gpu/status" -; } &&
    { [ ! -e "$gmu/status" ] || printf 'okay\000' | cmp -s "$gmu/status" -; }
}

matches_device() {
    local major minor actual
    [ -c "$1" ] && [ -r "$2/dev" ] && IFS=: read -r major minor < "$2/dev" || return 1
    case "$major" in ''|0*|*[!0-9]*) return 1;; esac
    case "$minor" in ''|0?*|*[!0-9]*) return 1;; esac
    [ "$major" -lt 4096 ] && [ "$minor" -lt 1048576 ] || return 1
    actual=$(stat -c '%t:%T' "$1") && [ "$actual" = "$(printf '%x:%x' "$major" "$minor")" ]
}

# The early devtmpfs and Android /dev need not be the same filesystem.
# Rediscover the primary under this binding and recheck it after KGSL loads.
display() {
    local p n card= panel remaining=6
    [ -d "$sys/module/msm_drm" ] && [ ! -e "$drivers/msm-mdss/ae00000.display-subsystem" ] || return 1
    for p in "$mdp"/drm/card[0-9]*; do
        [ -d "$p" ] || continue
        n=${p##*/card}
        case "$n" in ''|*[!0-9]*) continue;; esac
        [ -z "$card" ] || return 1
        card=card$n
    done
    [ -n "$card" ] && [ "$(cat "$mdp/drm/$card/dev")" = "226:${card#card}" ] || return 1
    # ueventd can still be populating /dev. Wait for missing nodes only,
    # without accepting a different device at an already populated path.
    while [ ! -e "$dev/dri/$card" ] || [ ! -e "$dev/dma_heap/qcom,system" ]; do
        [ "$1" = before ] && [ "$remaining" -gt 0 ] || return 1
        for p in "$dev/dri/$card" "$dev/dma_heap/qcom,system"; do
            if [ -e "$p" ] || [ -L "$p" ]; then
                case "$p" in
                    */dri/*) matches_device "$p" "$mdp/drm/$card" || return 1;;
                    *) matches_device "$p" "$sys/class/dma_heap/qcom,system" || return 1;;
                esac
            fi
        done
        sleep 1 || return 1
        remaining=$((remaining - 1))
    done
    panel=$mdp/drm/$card/$card-DSI-1
    matches_device "$dev/dri/$card" "$mdp/drm/$card" &&
        [ "$(cat "$panel/status")" = connected ] &&
        grep -Fxq 1200x2670x120cmd "$panel/modes" &&
        matches_device "$dev/dma_heap/qcom,system" "$sys/class/dma_heap/qcom,system" &&
        printf '%s\n' "$card" > "$once/$1"
}

absent() {
    [ ! -e "$sys/module/msm_kgsl" ] && [ ! -e "$dev/kgsl-3d0" ] &&
        [ ! -e "$sys/class/kgsl/kgsl-3d0" ] && [ ! -e "$drivers/kgsl-3d" ]
}

# The manifest is a build input. Compare all three fixed names in order,
# never read paths specified by the manifest, and never redistribute blobs.
verified() (
    cd "$1" || exit 1
    for file in gen70900_sqe.fw gmu_gen70900.bin gen70900_zap.mbn; do
        [ -f "$file" ] && [ -s "$file" ] || exit 1
    done
    sha256sum gen70900_sqe.fw gmu_gen70900.bin gen70900_zap.mbn >"$once/hashes" &&
        cmp -s "$once/hashes" "$res/fw.sha256"
)

copy_one() {
    local dir
    # Use the installer's search order. Never replace a present but
    # different version with one from a lower-priority location.
    for dir in "$vendor" "$odm" "$vendor_odm"; do
        if [ -e "$dir/$1" ] || [ -L "$dir/$1" ]; then
            [ -f "$dir/$1" ] && [ -s "$dir/$1" ] && cp "$dir/$1" "$2/"
            return $?
        fi
    done
    return 1
}

firmware() {
    local current before
    current=$(cat "$fwpath") || return 1
    if [ -n "$current" ]; then
        # Do not replace another driver's search directory.
        case "$current" in /*) ;; *) return 1;; esac
        verified "$current" || return 1
    else
        current=$once/fw
        mkdir "$current" &&
        copy_one gen70900_sqe.fw "$current" &&
        copy_one gmu_gen70900.bin "$current" &&
        copy_one gen70900_zap.mbn "$current" &&
        verified "$current" || return 1
        # Caller must serialize firmware setup until the barrier returns.
        before=$(cat "$fwpath") && [ -z "$before" ] &&
            printf %s "$current" >"$fwpath" || return 1
    fi
    [ "$(cat "$fwpath")" = "$current" ] && printf %s "$current" > "$once/path"
}

loaded() {
    local c=$sys/class/kgsl/kgsl-3d0 d
    [ -d "$sys/module/msm_kgsl" ] && matches_device "$dev/kgsl-3d0" "$c" &&
        [ "$c/device/of_node" -ef "$gpu" ] &&
        [ "$c/device/driver" -ef "$drivers/kgsl-3d" ] || return 1
    for d in "$drivers"/adreno-gen7-gmu/*; do
        [ -e "$d/of_node" ] && [ "$d/of_node" -ef "$gmu" ] && return 0
    done
    return 1
}

early_supply() {
    # At registration there is no mounted vendor. Leave the system-wide
    # firmware path alone. The board's early-init enables normal fallback.
    local current
    current=$(cat "$fwpath") && [ -z "$current" ] &&
        [ "$(cat "$fwconfig/ignore_sysfs_fallback")" = 0 ] &&
        [ -w "$fwconfig/force_sysfs_fallback" ] || return 1
    case "$(cat "$fwconfig/force_sysfs_fallback")" in 0|1) return 0;; *) return 1;; esac
}

ready() {
    local tries=10 current
    until loaded; do
        [ "$tries" -gt 0 ] && sleep 1 || return 1
        tries=$((tries - 1))
    done
    if [ "$early" = yes ]; then
        early_supply || return 1
    else
        current=$(cat "$once/path") &&
            [ "$(cat "$fwpath")" = "$current" ] && verified "$current" || return 1
    fi
    display after &&
        cmp -s "$once/before" "$once/after" && loaded
}

early=no
if [ "$#" = 1 ] && [ "$1" = --before-init ]; then
    early=yes
    shift
fi
[ "$#" = 0 ] || fail arguments
mkdir "$once" 2>/dev/null || fail "already attempted or no device filesystem"
[ -s "$res/msm_kgsl.ko" ] && { [ "$early" = yes ] || [ -s "$res/fw.sha256" ]; } || fail files
for app in cat cmp stat grep insmod sleep usleep; do
    command -v "$app" >/dev/null || fail "missing $app"
done
absent || fail "KGSL present"
bounded 5 board check_board
bounded 10 display display before
if [ "$early" = yes ]; then
    bounded 5 firmware early_supply
else
    command -v cp >/dev/null && command -v sha256sum >/dev/null || fail tools
    bounded 15 firmware firmware
fi
absent || fail "KGSL raced"
bounded 40 insmod insmod "$res/msm_kgsl.ko" houji_skip_snapshot=1
bounded 20 devices ready
IFS= read -r card < "$once/after" || fail card
[ "$early" != yes ] || log "firmware deferred to Android"
log "REGISTERED $card-DSI-1 kgsl-3d0 qcom,system"
