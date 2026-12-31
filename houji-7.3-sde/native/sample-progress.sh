#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# BusyBox. One invocation, two stable N3 samples. No device open or output file.
# A nonzero result means inadequate evidence, never a display failure.
set -u
export LC_ALL=C PATH=/bin:/system/bin
endpoint=0
if [ "$#" = 1 ] && [ "$1" = --endpoint ]; then
    # Internal input for one supervised private fence trial, never a report.
    endpoint=1
elif [ "$#" != 0 ]; then
    exit 2
fi
export endpoint

# One process group, including awk and any children. Only the supervisor of
# the reads can publish the pair. Do not wait for blocked I/O after SIGKILL.
setsid /bin/sh -s 2>/dev/null <<'COLLECT' &
set -eu
sys=/sys
root=$sys/bus/platform/drivers/msm_drm/ae00000.qcom,mdss_mdp/drm
set -- "$root"/card[0-9]*
[ "$#" = 1 ] || exit 1
card=$1
n=${card##*/card}
case "$n" in ''|0?*|*[!0-9]*) exit 1;; esac
panel=$card/card$n-DSI-1
dri=$sys/kernel/debug/dri/$n
set -- "$dri"/encoder[0-9]*/cmd_progress
[ "$#" = 1 ] || exit 1
cmd=$1
enc=${cmd%/*}
enc=${enc##*/encoder}
case "$enc" in ''|0*|*[!0-9]*) exit 1;; esac
identity() {
    set -- "$root"/card[0-9]*
    [ "$#" = 1 ] && [ "$1" = "$card" ] && [ "$card" -ef "$sys/class/drm/card$n" ] || return 1
    set -- "$dri"/encoder[0-9]*/cmd_progress
    [ "$#" = 1 ] && [ "$1" = "$cmd" ] || return 1
    stat -L -c '%d:%i' "$card" "$panel" "$cmd" "$dri/debug/core_irq"
}
before=$(identity)
rows=$(awk -v ep="$endpoint" -v n="$n" -v e="$enc" -v card="$card" -v panel="$panel" -v cmd="$cmd" -v dri="$dri" '
function one(path,    a,b) {
    if ((getline a < path)!=1 || (getline b < path)!=0) exit 1
    close(path)
    return a
}
function live(    id) {
    id=one(panel "/connector_id")
    if (one(card "/dev")!=("226:" n) || one(panel "/status")!="connected" ||
        one(panel "/enabled")!="enabled" || id!~/^[1-9][0-9]*$/ || id+0>4294967295 ||
        (cid && id!=cid)) exit 1
    cid=id
}
function ms(    a) {
    if (split(one("/proc/uptime"),a," ")!=2 || a[1]!~/^[0-9]+\.[0-9][0-9]$/) exit 1
    return int(a[1]*1000+0.5)
}
# KMS counters are u32. The old debugfs IRQ view uses %d.
function value(s,kind) {
    if (s!~/^(0|-?[1-9][0-9]*)$/ || s+0 < (kind ? -2147483648 : 0) ||
        s+0 > (kind ? 2147483647 : 4294967295)) exit 1
    return sprintf("%.0f",s+0+(kind==2 && s+0<0 ? 4294967296 : 0))
}
function progress(    i,j,k,line,part,v,row,r) {
    for (i=1;i<=4;i++) {
        if ((getline line < cmd)!=1 || split(line,part," ")!=(i==3 ? 5 : 6)) exit 1
        for (j=1;j<=(i==3 ? 5 : 6);j++) {
            k=keys[++r]
            if (split(part[j],v,"=")!=2 || v[1]!=k) exit 1
            p[k]=value(v[2],k=="wr_pending" || k=="done_pending")
            row=row " " k "=" p[k]
        }
    }
    if ((getline line < cmd)!=0) exit 1
    close(cmd)
    if (p["v"]+0!=1 || p["enc"]!=e || p["connector"]!=cid || p["crtc"]+0==0 ||
        p["wr_idx"]==p["done_idx"] || p["wr_idx"]+0>2147483647 || p["done_idx"]+0>2147483647) exit 1
    k=p["crtc"] "/" p["wr_idx"] "/" p["done_idx"] "/" p["route_change"]
    if (route!="" && k!=route) exit 1
    route=k
    return row
}
function irqs(path,    r,line,a,wr,done,x,y) {
    while ((r=getline line < path)>0) {
        if (line!~/^idx:[0-9]+ irq:-?[0-9]+ enable:-?[0-9]+ cb:[0-9]+$/) exit 1
        split(line,a,/[ :]/)
        if (a[2]==p["wr_idx"]) { wr=value(a[4],2); x++ }
        if (a[2]==p["done_idx"]) { done=value(a[4],2); y++ }
    }
    close(path)
    if (r<0 || x!=1 || y!=1) exit 1
    return " wr_irq=" wr " done_irq=" done
}
function timelines(path,    i,j,line,a,k,v,num,rec,row) {
    for (i=1;i<=2;i++) {
        if ((getline line < path)!=1 || split(line,a," ")!=5) exit 1
        rec=""
        for (j=1;j<=5;j++) {
            k=(i==1 ? "release_" : "retire_") terms[j]
            if (split(a[j],v,"=")!=2 || v[1]!=k) exit 1
            num=value(v[2],0)
            if (j==1 && num!=(i==1 ? p["crtc"] : cid)) exit 1
            if (ep && j==2) commit=num
            if (ep && j==3 && num!=commit) exit 3
            rec=rec (j==1 ? "" : " ") k "=" num
        }
        if (line!=rec) exit 1
        row=row " " rec
    }
    if ((getline line < path)!=0) exit 1
    close(path)
    return row
}
function sample(    a,b,c) {
    live()
    a=progress()
    b=irqs(dri "/debug/core_irq")
    c=timelines(dri "/crtc" p["crtc"] "/cmd_timelines")
    return " card=" n a b c
}
function stable(    a,b) {
    a=sample()
    b=sample()
    if (a!=b) exit 3
    live()
    return b
}
BEGIN {
    split("v enc connector crtc wr_idx done_idx route_change skip reset empty fb changed start auto wr_cb done_cb idle wr_expired done_expired replay wr_pending done_pending underrun",keys)
    split("id commit done error reset",terms)
    first=stable()
    t=ms()
    if (ep) {
        if (p["wr_pending"]!=0 || p["done_pending"]!=0) exit 3
        printf "%.0f%s\n",t,first
        exit 0
    }
    for (i=0;i<4;i++) {
        if (system("sleep 0.5")!=0) exit 1
        live()
    }
    last=stable()
    dt=ms()-t
    if (dt<1000 || dt>10000) exit 3
    print "HOUJI-CMD: sample=1" first " elapsed_ms=0"
    print "HOUJI-CMD: sample=2" last " elapsed_ms=" dt
}' )
after=$(identity)
[ -n "$before" ] && [ "$before" = "$after" ] && [ -n "$rows" ] || exit 1
if [ "$endpoint" = 1 ]; then
    printf '%s ' "$(printf '%s' "$before" | tr '\n' /)"
fi
printf '%s\n' "$rows"
COLLECT
pid=$!
ticks=100
while kill -0 "$pid" 2>/dev/null; do
    if [ "$ticks" -le 0 ] || ! sleep 0.1; then
        kill -9 "-$pid" 2>/dev/null || kill -9 "$pid" 2>/dev/null
        exit 124
    fi
    ticks=$((ticks-1))
done
wait "$pid"
