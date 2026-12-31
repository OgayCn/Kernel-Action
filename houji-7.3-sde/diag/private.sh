# SPDX-License-Identifier: GPL-2.0-only
# Appended only to the N3 combined diagnostic. One DRM client, one extra pass.
coexist_mode=--coexist-fences
test_help='Watch the line move down, pause, move up, then down once more.'

private_wait() {
    local phase="$1" ticks="$2"
    while [ "$ticks" -gt 0 ]; do
        kill -0 "$kms_pid" 2>/dev/null || return 1
        if grep -Eq '^KMS-TEST: .*(FAILED|TIMEOUT)' "$G"; then return 1; fi
        if grep -Fxq "KMS-TEST: $phase" "$G"; then
            [ "$(grep -Fxc "KMS-TEST: $phase" "$G")" = 1 ]
            return $?
        fi
        sleep 0.1
        ticks=$((ticks-1))
    done
    hang "private $phase"
    return 1
}

# The device and inode numbers in a local endpoint only identify a rebind.
# They are checked here, never exported. Accept the same card, route and
# objects, and two quiet snapshots bracketing exactly the third pass.
private_pair() {
    printf '%s\n%s\n' "$1" "$2" | awk -v card="$handoff_card" '
        {
            if (NF != 38 || $1 !~ /^[0-9]+:[0-9]+\/[0-9]+:[0-9]+\/[0-9]+:[0-9]+\/[0-9]+:[0-9]+$/ ||
                $2 !~ /^[0-9]+$/ || $3 != ("card=" substr(card,5))) bad=1
            if (NR==1) { id=$1; t=$2 }
            else if ($1!=id) bad=1
            for (i=3;i<=NF;i++) {
                if (split($i,a,"=")!=2 || a[1]!~/^[a-z_]+$/ || a[2]!~/^[0-9]+$/ || a[2]+0>4294967295) bad=1
                k=a[1]
                if (++seen[NR,k]!=1) bad=1
                if (NR==1) { names[i]=k; first[k]=a[2] }
                if (NR==2 && (names[i]!=k || ((i<=10 || k=="release_id" || k=="retire_id") && first[k]!=a[2]))) bad=1
                v[k]=a[2]; row[NR]=row[NR] " " $i
            }
            if (v["release_commit"]!=v["release_done"] || v["retire_commit"]!=v["retire_done"] ||
                v["wr_pending"]+0 || v["done_pending"]+0 || v["release_id"]!=v["crtc"] ||
                v["retire_id"]!=v["connector"]) bad=1
        }
        END {
            dt=$2-t
            if (NR!=2 || bad || dt<1000 || dt>10000) exit 1
            print "HOUJI-CMD: sample=1" row[1] " elapsed_ms=0"
            print "HOUJI-CMD: sample=2" row[2] " elapsed_ms=" dt
        }'
}

private_before() {
    private_wait 'PRIVATE READY' 600 &&
        coexist_series 19 &&
        dmesg | display_rd_ok 480 &&
        ! grep -Eq '^KMS-TEST: (PRIVATE BEGIN|PRIVATE verified|COEXIST PASSED)' "$G" &&
        private_first=$(/bin/sh "$H/sample-progress.sh" --endpoint) &&
        [ -n "$private_first" ] &&
        kill -0 "$kms_pid" 2>/dev/null
}

private_trial() {
    local private_first= last= rows=
    if ! private_before; then
        kill -USR2 "$kms_pid" 2>/dev/null || :
        mark "private baseline FAILED"
        return 1
    fi
    mark "private baseline ready"
    kill -USR1 "$kms_pid" 2>/dev/null || { mark "private resume FAILED"; return 1; }
    private_wait 'COEXIST PASSED' 130 || { mark "private completion FAILED"; return 1; }
    [ "$(grep -Fxc 'KMS-TEST: PRIVATE BEGIN release retire' "$G")" = 1 ] &&
        [ "$(grep -Ec '^KMS-TEST: PRIVATE verified commits=240 pairs=240 elapsed_us=[1-9][0-9]*$' "$G")" = 1 ] ||
        { mark "private counters FAILED"; return 1; }
    last=$(/bin/sh "$H/sample-progress.sh" --endpoint) &&
        rows=$(private_pair "$private_first" "$last") && [ -n "$rows" ] ||
        { mark "private endpoints FAILED"; return 1; }
    printf '%s\n' "$rows" >>"$G" || return 1
    mark "private endpoints recorded"
}
