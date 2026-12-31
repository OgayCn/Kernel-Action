#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# One early handoff on houji N3, before opening any DRM clients.
# Run as a separate BusyBox sh process with stderr directed to the boot log.
set -u
export PATH=/houji/bin:/bin
sys=/sys
dev=/dev
module=/houji/msm_drm.ko
once=$dev/.houji-sde-once
tree=$sys/firmware/devicetree/base
drivers=$sys/bus/platform/drivers
mdss=ae00000.display-subsystem
old=$drivers/msm-mdss/$mdss
new=$drivers/msm_drm/ae00000.qcom,mdss_mdp

log() {
    echo "HOUJI-SDE-EARLY: $*" >&2
    # Keep the last step even if the diagnostic resets during unbind or probe.
    # Its supervisor captures stderr separately and checks our exit status.
    if [ "${HOUJI_SDE_DIAG:-}" = 1 ]; then
        [ -c "$dev/kmsg" ] && echo "<0>HOUJI-SDE-EARLY: $*" >"$dev/kmsg"
        [ ! -c "$dev/pmsg0" ] || echo "HOUJI-SDE-EARLY: $*" 2>/dev/null >"$dev/pmsg0" || :
    fi
}
fail() { log "FAILED $*"; exit 1; }

# A driver can block even on sysfs reads. Do not wait for a task stuck in
# the kernel after its deadline. All errors stop the parent before the next step.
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
        usleep 100000 || fail "timer $phase"
        ticks=$((ticks - 1))
    done
    wait "$pid" || { rc=$?; fail "$phase rc=$rc"; }
}

dt_string() { [ "$(tr '\000' '\n' < "$1")" = "$2" ]; }
available() {
    [ -d "$1" ] || return 1
    [ ! -e "$1/status" ] || dt_string "$1/status" okay || dt_string "$1/status" ok
}
check_tree() {
    local holder=$tree/sde-holder mdp panel dsi first ctrl phy node
    mdp=$holder/qcom,mdss_mdp@ae00000
    dsi=$holder/qcom,dsi-display-primary
    ctrl=$holder/qcom,mdss_dsi_ctrl0@ae94000
    phy=$holder/qcom,mdss_dsi_phy0@ae95500
    panel=$mdp/qcom,mdss_dsi_n3_42_0d_0a_dsc_cmd
    first=$panel/qcom,mdss-dsi-display-timings/timing@0
    for node in "$mdp" "$dsi" "$ctrl" "$phy" "$panel" "$holder/qcom,smmu_sde_unsec_cb"; do
        available "$node" || return 1
    done
    [ -d "$tree/soc" ] && [ ! -e "$tree/soc@0" ] &&
    dt_string "$tree/model" "Xiaomi 14" &&
    dt_string "$tree/soc/display-subsystem@ae00000/compatible" qcom,sm8650-mdss &&
    dt_string "$holder/compatible" houji,sde-holder &&
    dt_string "$holder/status" disabled &&
    dt_string "$mdp/compatible" qcom,sde-kms &&
    dt_string "$dsi/compatible" qcom,dsi-display &&
    dt_string "$dsi/label" primary &&
    [ -s "$ctrl/phandle" ] && cmp -s "$dsi/qcom,dsi-ctrl" "$ctrl/phandle" &&
    [ -s "$phy/phandle" ] && cmp -s "$dsi/qcom,dsi-phy" "$phy/phandle" &&
    [ -s "$mdp/phandle" ] && cmp -s "$dsi/qcom,mdp" "$mdp/phandle" &&
    [ -s "$panel/phandle" ] && cmp -s "$dsi/qcom,dsi-default-panel" "$panel/phandle" &&
    dt_string "$panel/qcom,mdss-dsi-panel-type" dsi_cmd_mode &&
    [ ! -e "$panel/qcom,spr-pack-type" ] &&
    printf '\000\000\116\063\000\102\015\000' | cmp -s "$panel/mi,panel-id" - &&
    printf '\000\000\004\260' | cmp -s "$first/qcom,mdss-dsi-panel-width" - &&
    printf '\000\000\012\156' | cmp -s "$first/qcom,mdss-dsi-panel-height" - &&
    printf '\000\000\000\021' | cmp -s "$first/qcom,mdss-dsc-version" - &&
    printf '\000\000\000\000' | cmp -s "$first/qcom,src-chroma-format" -
}

# drm_sysfs_connector_add parents each connector under its actual card.
# Require the primary DSI there, never a similarly named monitor on another card.
panel_ready() {
    local path card= n dsi status mode
    for path in "$1"/drm/card[0-9]*; do
        [ -d "$path" ] || continue
        n=${path##*/card}
        case "$n" in ''|*[!0-9]*) continue;; esac
        [ -z "$card" ] || return 1
        card=card$n
    done
    [ -n "$card" ] && [ -c "$dev/dri/$card" ] || return 1
    [ "$(stat -c '%t:%T' "$dev/dri/$card")" = "$(printf 'e2:%x' "${card#card}")" ] || return 1
    dsi=$1/drm/$card/$card-DSI-1
    [ -r "$dsi/status" ] && IFS= read -r status < "$dsi/status" &&
        [ "$status" = connected ] || return 1
    [ -r "$dsi/modes" ] || return 1
    while IFS= read -r mode; do
        case "$1:$mode" in
            "$old/ae01000.display-controller:1200x2670"|"$new:1200x2670x120cmd")
                printf '%s\n' "$card" > "$once/card"
                return $? ;;
        esac
    done < "$dsi/modes"
    return 1
}

wait_panel() {
    local retries=$2
    until panel_ready "$1"; do
        [ "$retries" -gt 0 ] || return 1
        retries=$((retries - 1))
        sleep 1 || return 1
    done
}

not_loaded() { [ ! -e "$sys/module/msm_drm" ] && [ ! -e "$drivers/msm_drm" ]; }
release_console() {
    local v name bound
    for v in "$sys"/class/vtconsole/vtcon*; do
        [ -d "$v" ] || continue
        IFS= read -r name < "$v/name" || return 1
        case "$name" in *"frame buffer"*) ;; *) continue;; esac
        IFS= read -r bound < "$v/bind" || return 1
        [ "$bound" = 0 ] && continue
        [ "$bound" = 1 ] && echo 0 > "$v/bind" &&
            IFS= read -r bound < "$v/bind" && [ "$bound" = 0 ] || return 1
    done
    return 0
}

unbind_mdss() {
    not_loaded && [ -d "$old" ] &&
        echo "$mdss" > "$drivers/msm-mdss/unbind"
}
released() {
    [ ! -e "$old" ] && [ ! -e "$sys/class/drm/$previous" ] &&
        [ ! -e "$dev/dri/$previous" ] && not_loaded
}
wait_release() {
    local left=5
    until released; do
        [ "$left" -gt 0 ] || return 1
        left=$((left - 1))
        sleep 1 || return 1
    done
    sleep 1 && released
}

[ "$#" = 0 ] || fail arguments
mkdir "$once" 2>/dev/null || fail "already attempted or no devtmpfs"
[ -f "$module" ] && [ -r "$module" ] && [ -s "$module" ] || fail module
for app in tr cmp stat insmod sleep usleep; do
    command -v "$app" >/dev/null || fail "missing $app"
done
not_loaded || fail "SDE present"
bounded 5 board check_tree
bounded 12 upstream wait_panel "$old/ae01000.display-controller" 10
IFS= read -r previous < "$once/card" || fail upstream
log "upstream $previous-DSI-1"
[ -w "$drivers/msm-mdss/unbind" ] && not_loaded || fail "cannot release"
bounded 10 console release_console
bounded 20 unbind unbind_mdss
bounded 8 release wait_release
if [ "${HOUJI_NATIVE_REPORT:-}" = 1 ]; then
    set -- houji_native_report=1
fi
bounded 40 insmod insmod "$module" "$@"
[ -d "$sys/module/msm_drm" ] && [ ! -e "$old" ] || fail "module state"
bounded 22 vendor wait_panel "$new" 20
IFS= read -r current < "$once/card" || fail vendor
[ ! -e "$old" ] && [ -d "$new" ] || fail "binding changed"
log "READY msm_drm $current-DSI-1 connected 1200x2670"
