#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# One passive observation. No mounts, device opens, driver changes or files.
# Only an already readable, colocated sample-progress.sh supplies counters.
set -u
export LC_ALL=C PATH=/houji/bin:/bin:/system/bin
[ "$#" = 0 ] || exit 2
exec 2>&-
case "$0" in */*) here=${0%/*};; *) here=.;; esac
sys=/sys
drivers=$sys/bus/platform/drivers
soc=$sys/firmware/devicetree/base/soc
root=$drivers/msm_drm/ae00000.qcom,mdss_mdp/drm
gpu=$sys/class/kgsl/kgsl-3d0
drm=unknown panel=unknown enabled=unknown kgsl=unknown gmu=unknown heap=unknown

# No raw string from sysfs may reach stdout. Accept a single canonical line.
attribute() {
    [ -f "$1" ] && [ -r "$1" ] || return 1
    timeout -s KILL 2 awk -v kind="$2" -v n="${3-}" '
        NR > 1 { exit 1 }
        { v=$0 }
        END {
            if (NR!=1) exit 1
            if (kind=="status" && (v=="connected" || v=="disconnected")) print v
            else if (kind=="enabled" && (v=="enabled" || v=="disabled")) print v
            else if (kind=="card" && v==("226:" n)) print "registered"
            else if (kind=="misc" && v~/^10:(0|[1-9][0-9]*)$/ &&
                     split(v,a,":")==2 && a[2]+0<1048576) print "registered"
            else if (kind=="dev" && v~/^[1-9][0-9]*:(0|[1-9][0-9]*)$/ &&
                     split(v,a,":")==2 && a[1]+0<4096 && a[2]+0<1048576) print "registered"
            else exit 1
        }' "$1"
}

# Resolve one primary through the driver binding and class. Kernel primary
# minors can also be allocated above the 64-191 control/render range.
primary() {
    set -- "$root"/card[0-9]*
    [ "$#" = 1 ] && [ -d "$1" ] || return 1
    card=$1
    n=${card##*/card}
    case "$n" in ''|0?*|*[!0-9]*) return 1;; esac
    [ "$n" -lt 1048576 ] && { [ "$n" -lt 64 ] || [ "$n" -ge 192 ]; } &&
        [ "$card" -ef "$sys/class/drm/card$n" ]
}

if primary; then
    dsi=$card/card$n-DSI-1
    drm=$(attribute "$card/dev" card "$n") || drm=unknown
    panel=$(attribute "$dsi/status" status) || panel=unknown
    enabled=$(attribute "$dsi/enabled" enabled) || enabled=unknown
fi
if [ "$gpu/device/driver" -ef "$drivers/kgsl-3d" ] &&
   [ "$gpu/device/of_node" -ef "$soc/qcom,kgsl-3d0@3d00000" ]; then
    kgsl=$(attribute "$gpu/dev" dev) || kgsl=unknown
fi
for node in "$drivers"/adreno-gen7-gmu/*; do
    [ -d "$node" ] && [ "$node/of_node" -ef "$soc/qcom,gmu@3d68000" ] || continue
    gmu=bound
    break
done
heap=$(attribute "$sys/class/dma_heap/qcom,system/dev" dev) || heap=unknown
printf 'HOUJI-OBSERVE: drm=%s panel=%s enabled=%s gpu=%s gmu=%s heap=%s\n' \
    "$drm" "$panel" "$enabled" "$kgsl" "$gmu" "$heap"

# The early hypervisor banner does not imply RM probe success. Never open
# the misc device or inspect the transport, capabilities or guest state.
rm_state=unknown aux=unknown client=unknown
parent=$sys/devices/virtual/misc/gunyah
bus=$sys/bus/auxiliary
name=gunyah_rsc_mgr.gh_rm_core.0
if [ -d "$parent" ] && [ "$sys/class/misc/gunyah" -ef "$parent" ]; then
    rm_state=$(attribute "$parent/dev" misc) || rm_state=unknown
    if [ "$rm_state" = registered ] && [ -d "$parent/$name" ] &&
       [ "$bus/devices/$name" -ef "$parent/$name" ]; then
        aux=present
        if [ -d "$parent/$name/driver" ] &&
           [ "$parent/$name/driver/$name" -ef "$parent/$name" ]; then
            client=attached
        fi
    fi
fi
printf 'HOUJI-OBSERVE: rm=%s aux=%s client=%s\n' "$rm_state" "$aux" "$client"

# A DT entry may be disabled, unpopulated or still waiting for a driver.
# An independent class device can exist while a platform probe is incomplete.
platform_status() {
    [ -d "$1" ] || { printf unknown; return; }
    found=0
    for dev in "$drivers/$2"/*; do
        [ -d "$dev" ] && [ "$dev/of_node" -ef "$1" ] &&
            [ "$dev/driver" -ef "$drivers/$2" ] &&
            [ "$sys/bus/platform/devices/${dev##*/}" -ef "$dev" ] || continue
        found=$((found + 1))
    done
    if [ "$found" -eq 1 ]; then printf attached; else printf node; fi
}
smci=$sys/devices/virtual/smcinvoke/smcinvoke
class=unknown
if [ -d "$smci" ] && [ "$sys/class/smcinvoke/smcinvoke" -ef "$smci" ]; then
    class=$(attribute "$smci/dev" dev) || class=unknown
fi
printf 'HOUJI-OBSERVE: buffer=%s owner=%s invoke=%s invoke_class=%s\n' \
    "$(platform_status "$soc/qcom,secure-buffer" qcom_secure_buffer)" \
    "$(platform_status "$soc/qcom,mem-buf" mem-buf)" \
    "$(platform_status "$sys/firmware/devicetree/base/firmware/qcom_smcinvoke" smcinvoke)" "$class"

# Consume only one invocation. Do not emit the two input rows, route, device
# numbers, timestamps or absolute counters. Mirror check-progress.py v1.
observe_progress() {
    [ -f "$here/sample-progress.sh" ] && [ -r "$here/sample-progress.sh" ] || return 1
    rows=$(sh "$here/sample-progress.sh") || return 1
    printf '%s\n' "$rows" | awk -v card="$n" '
        BEGIN {
            count=split("sample card v enc connector crtc wr_idx done_idx route_change skip reset empty fb changed start auto wr_cb done_cb idle wr_expired done_expired replay wr_pending done_pending underrun wr_irq done_irq release_id release_commit release_done release_error release_reset retire_id retire_commit retire_done retire_error retire_reset elapsed_ms", keys)
            split("fb start wr_cb done_cb wr_irq done_irq release_commit release_done retire_commit retire_done", signals)
            split("reset idle wr_expired done_expired replay underrun release_error release_reset retire_error retire_reset", errors)
            split("empty skip auto", other)
        }
        {
            if (NR>2 || $1!="HOUJI-CMD:" || NF!=count+1) { bad=1; next }
            for (i=1;i<=count;i++) {
                k=keys[i]
                if (split($(i+1),a,"=")!=2 || a[1]!=k || a[2]!~/^(0|[1-9][0-9]*)$/ ||
                    a[2]+0>4294967295) bad=1
                v[k]=a[2]+0
                if (NR==1) base[k]=v[k]
                else if (i>=2 && i<=9 && v[k]!=base[k]) bad=1
            }
            if (v["sample"]!=NR || v["v"]!=1 || v["card"]!=card ||
                !v["connector"] || !v["crtc"] || !v["enc"] || v["enc"]==v["connector"] ||
                v["enc"]==v["crtc"] || v["crtc"]==v["connector"] ||
                v["wr_idx"]==v["done_idx"] || v["wr_idx"]>2147483647 || v["done_idx"]>2147483647 ||
                v["release_id"]!=v["crtc"] || v["retire_id"]!=v["connector"]) bad=1
            if (v["wr_pending"] || v["done_pending"] || v["release_commit"]!=v["release_done"] ||
                v["retire_commit"]!=v["retire_done"]) pending=1
        }
        function delta(k,   d) {
            d=v[k]-base[k]
            if (d<0) d+=4294967296
            if (d>limit) bad=1
            return d
        }
        END {
            dt=v["elapsed_ms"]
            if (NR!=2 || bad || base["elapsed_ms"] || dt<1000 || dt>10000) exit 1
            limit=int((130*dt+999)/1000)+2
            start=delta("start")
            for (i in signals) if (delta(signals[i])!=start) different=1
            for (i in errors) if (delta(errors[i])) exception=1
            for (i in other) if (delta(other[i])) untracked=1
            if (delta("changed")>delta("fb") || bad) exit 1
            if (exception) print "exception"
            else if (pending || untracked) exit 1
            else if (different) print "different"
            else if (!start) print "quiet"
            else if (start>1) print "matching"
            else exit 1
        }'
}

counts=unknown
if [ "$drm:$panel:$enabled" = registered:connected:enabled ]; then
    counts=$(observe_progress) || counts=unknown
fi
printf 'HOUJI-OBSERVE: counters=%s\n' "$counts"
