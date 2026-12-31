# SPDX-License-Identifier: GPL-2.0-only
# Optional preflight on the text console. The shell handles only totals.
# No controller writes, Linux input events or recovery requests.
touch_snapshot() {
    local counts recovered before after rest
    IFS=' ' read -r before rest </proc/uptime &&
        IFS= read -r recovered </sys/kernel/debug/houji-touch/recoveries &&
        IFS= read -r counts </sys/kernel/debug/houji-touch/counters &&
        IFS=' ' read -r after rest </proc/uptime &&
        printf '%s %s %s %s\n' "$before" "$after" "$recovered" "$counts"
}

touch_deltas() {
    awk '
        BEGIN {
            n=split("irq c0 c0_1564 native_11 other message_errors parse_errors empty inactive active multi pressed released forced", name)
            stage[2]="idle"; stage[3]="single"; stage[4]="double"
        }
        function uint(x) { return x ~ /^[0-9]+$/ && length(x)<=10 && x+0<=4294967295 }
        {
            if (NR>4 || NF!=n+3 || $1 !~ /^[0-9]+\.[0-9][0-9]$/ ||
                $2 !~ /^[0-9]+\.[0-9][0-9]$/ || $2+0<$1+0 || $2-$1>0.5 ||
                !uint($3)) exit 1
            if (NR==1) reset=$3
            t=$2+0
            if (NR>1) {
                secs=(NR==2 ? 4 : 8)
                if (t-last<secs-0.1 || t-last>secs+2 || $3!=reset) exit 1
            }
            last=t
            for (i=1; i<=n; i++) {
                if (split($(i+3),p,"=")!=2 || p[1]!=name[i] || !uint(p[2])) exit 1
                v[i]=p[2]+0
                d[i]=v[i]-old[i]
                if (d[i]<0) exit 1
                old[i]=v[i]
            }
            # Every boundary has zero held slots. A non-multi active frame
            # can add one slot, a multi frame up to 16 (four-bit slot ID).
            # The final release needs an empty/inactive frame or a forced drop.
            if (d[1]!=d[2]+d[4]+d[5]+d[6] || d[3]>d[2] ||
                d[4]!=d[7]+d[8]+d[9]+d[10] || d[11]>d[10] ||
                d[12]>d[10]+15*d[11] || (d[10] && d[12]<(d[11] ? 2 : 1)) ||
                (d[10] && !d[14] && !d[8] && !d[9]) || d[13]>16*(d[4]-d[7]) ||
                d[14]>16*(d[6]+d[7]) || v[12]!=v[13]+v[14]) exit 1
            if (NR>1) {
                s="TOUCH-TEST: " stage[NR]
                for (i=1; i<=n; i++) s=s " " name[i] "=" sprintf("%.0f",d[i])
                lines[NR]=s
            }
            good++
        }
        END {
            if (NR!=4 || good!=4) exit 1
            for (i=2; i<=4; i++) print lines[i]
        }'
}

touch_trial() {
    local logs
    # Foreground only. Neither stdout nor FD 4 contains individual frames.
    # FD 3 duplicates the text console before stdout is redirected.
    limited 26 "$H/tcmtest" "$1" 3>&1 >/tmp/tcm-counts 4>/tmp/tcm-levels &&
        logs=$(touch_deltas </tmp/tcm-counts) || return 1
    { cat /tmp/tcm-levels &&
        printf 'TOUCH-TEST: coexist preflight v1\n%s\n' "$logs"; } >/tmp/tcm-trial
}

touch_signal() {
    # Separate processes reset the estimator and close the sensor in the
    # break. Never reuse control records as if they were active records.
    printf 'SENSOR: watch then press v1\n' >>"$G"
    if touch_trial --watch &&
       sed -e 's/^LEVEL:/QL:/' -e 's/^TOUCH-TEST:/QT:/' -e 's/^PAIR:/QP:/' /tmp/tcm-trial >>"$G"; then
        printf '\n First round done. Keep hands off. Next round starts in 4 seconds.\n'
        if sleep 4 && touch_trial --press; then
            cat /tmp/tcm-trial >>"$G"
            return
        fi
    fi
    printf 'LEVEL: unavailable\nTOUCH-TEST: coexist preflight v1\nTOUCH-TEST: unavailable\n' >>"$G"
}

touch_test() {
    local a b c d logs
    printf '\033[2J\033[H\n\n TOUCH 1/3   Hands off the screen for 4 seconds.\n'
    a=$(touch_snapshot) || return 1
    sleep 4
    b=$(touch_snapshot) || return 1
    printf '\n TOUCH 2/3   One finger. Touch, slide a little, then lift.\n'
    sleep 6
    printf ' Hands off.\n'
    sleep 2
    c=$(touch_snapshot) || return 1
    printf '\n TOUCH 3/3   Two fingers together. Lift one, then the other.\n'
    sleep 6
    printf ' Hands off.\n'
    sleep 2
    d=$(touch_snapshot) || return 1
    logs=$(printf '%s\n' "$a" "$b" "$c" "$d" | touch_deltas) || return 1
    printf '%s\n' "$logs" >>"$G"
}
