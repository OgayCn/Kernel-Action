# SPDX-License-Identifier: GPL-2.0-only
# The optional combined image installs this file as /houji/gpu.sh. Keep the
# display-only boot, storage and recovery path shared. Never source GPU-DIAG's
# other key handler or run its command submission loop here.
. /houji/display.sh
. /houji/touch.sh
test_title='DISPLAY + GPU TEST'
coexist_mode=--coexist-prime
test_help='Watch the line move down, pause, then move up.'
test_pass='KMS events PASSED before and after KGSL open, check both phases by eye'

before_display() {
    # Keep the text display until both trials finish. Never offer the old
    # one-round instructions if the paired program is unavailable.
    # Missing touch evidence is independent of the display verdict.
    if [ "$fw" = ok ] && coexist_board; then
        if [ -x "$H/tcmtest" ]; then
            touch_signal
            return
        fi
        printf 'SENSOR: watch then press v1\nLEVEL: unavailable\nTOUCH-TEST: coexist preflight v1\nTOUCH-TEST: unavailable\n' >>"$G"
    fi
}

coexist_board() {
    local soc=/sys/firmware/devicetree/base/soc
    [ "$model" = "Xiaomi 14" ] &&
        [ -d "$soc/dwc3@a600000" ] && [ ! -e "$soc/usb@a600000" ] && [ ! -e "$soc@0" ] &&
        [ "$(tr -d '\000' < "$soc/gpu@3d00000/status")" = disabled ] &&
        [ "$(tr -d '\000' < "$soc/gmu@3d6a000/status")" = disabled ] &&
        [ "$(tr '\000' '\n' < "$soc/qcom,kgsl-3d0@3d00000/compatible" | head -n 1)" = qcom,adreno-gpu-gen7-9-1 ] &&
        [ ! -e /dev/kgsl-3d0 ] && [ ! -d /sys/module/msm_kgsl ]
}

gpu_boot() {
    display_boot
    grep -qs 'HOUJI-GPU' /sys/fs/pstore/* && gpu=review
    if (cd "$H/fw" && sha256sum -c "$H/fw.sha256") >>"$G" 2>&1; then
        fw=ok
    else
        fw=BAD; gpu=done; result='coexist firmware check FAILED'
        echo "$result" >>"$G"
        return
    fi
    if ! coexist_board; then
        gpu=done; result='coexist board check FAILED'; echo "$result" >>"$G"
    elif [ ! -s "$H/sde-handoff.sh" ]; then
        gpu=done; result='coexist early script check FAILED'; echo "$result" >>"$G"
    fi
}

gpu_selftest() {
    display_selftest
    [ "$model" = linux,dummy-virt ] || return
    local rc=0 testlog=/tmp/early-check
    limited 10 /bin/sh "$H/sde-handoff.sh" >"$testlog" 2>&1 || rc=$?
    if [ "$rc" = 1 ] && [ "$(cat "$testlog")" = "HOUJI-SDE-EARLY: start board
HOUJI-SDE-EARLY: FAILED board rc=1" ]; then
        echo "HOUJI-INIT: coexist early handoff rejects dummy board"
    else
        echo "HOUJI-INIT: coexist early handoff selftest FAILED rc=$rc"
    fi
    rc=0
    if [ "$coexist_mode" = --coexist-fences ]; then
        limited 13 /bin/sh "$H/sample-progress.sh" --endpoint >"$testlog" 2>&1 || rc=$?
        if [ "$rc" = 1 ] && [ ! -s "$testlog" ]; then
            echo "HOUJI-INIT: private sampler rejects missing card"
        else
            echo "HOUJI-INIT: private sampler selftest FAILED rc=$rc"
        fi
        rc=0
    fi
    HOUJI_QEMU_STDOUT_ONLY=1 "$H/kmstest" "$coexist_mode" || rc=$?
    echo "HOUJI-INIT: coexist no display returns $rc firmware $fw state $gpu"
}

# Never fall back to display_prepare. Capture the child's return code directly,
# without a pipeline whose reader could block on a stuck worker's inherited fd.
coexist_handoff() {
    local rc=0
    mark "coexist handoff v1 /soc"
    [ -s "$H/sde-handoff.sh" ] || { mark "coexist early script check FAILED"; return 1; }
    limited 135 env HOUJI_SDE_DIAG=1 /bin/sh "$H/sde-handoff.sh" >>"$G" 2>&1 || rc=$?
    mark "coexist handoff returned $rc"
    if [ "$rc" = 124 ] || grep -q '^HOUJI-SDE-EARLY: TIMEOUT ' "$G"; then
        hang "coexist handoff"; return 1
    fi
    [ "$rc" = 0 ] || return 1
    handoff_card=$(awk '
        BEGIN { split("board upstream - console unbind release insmod vendor", phases) }
        /^HOUJI-SDE-EARLY:/ {
            ++n
            if (n == 3) {
                if ($0 !~ /^HOUJI-SDE-EARLY: upstream card[0-9]+-DSI-1$/) bad++
            } else if (n == 9) {
                if ($0 !~ /^HOUJI-SDE-EARLY: READY msm_drm card[0-9]+-DSI-1 connected 1200x2670$/) bad++
                card=$4; sub(/-DSI-1$/, "", card)
            } else if ($0 != "HOUJI-SDE-EARLY: start " phases[n]) bad++
        }
        END { if (n != 9 || bad) exit 1; print card }
    ' "$G") || { mark "coexist handoff sequence FAILED"; return 1; }
}

# Accept exactly one start marker and check all power-off results following
# that marker. A successful close() alone cannot prove that power-down worked.
coexist_power() {
    awk '
        /HOUJI-SDE: coexist KGSL open START$/ { starts++ }
        starts && /KGSL-STEP: GPU power off returned / {
            count++
            if ($0 !~ / returned 0$/) bad++
        }
        END { print starts + 0, count + 0, bad + 0 }
    '
}

coexist_wait() {
    local phase="$1" elapsed=0
    while [ "$elapsed" -lt 60 ]; do
        if ! kill -0 "$kms_pid" 2>/dev/null; then
            mark "coexist $phase FAILED, kmstest exited"; return 1
        fi
        if grep -Fxq "KMS-TEST: COEXIST $phase" "$G"; then
            [ "$(grep -Fxc "KMS-TEST: COEXIST $phase" "$G")" = 1 ] &&
                ! grep -Eq '^KMS-TEST: .*(FAILED|TIMEOUT)' "$G" &&
                kill -0 "$kms_pid" 2>/dev/null && return 0
            mark "coexist $phase FAILED, inconsistent kmstest log"; return 1
        fi
        sleep 1; elapsed=$((elapsed+1))
    done
    kill -9 "$kms_pid" 2>/dev/null
    hang "coexist $phase"; return 1
}

coexist_exec() {
    local what="$1" rc=0; shift
    limited 40 "$@" >>"$G" 2>&1 || rc=$?
    mark "coexist $what returned $rc"
    if [ "$rc" = 124 ]; then hang "coexist $what"; fi
    return "$rc"
}

coexist_gpu() {
    local path=/sys/module/firmware_class/parameters/path elapsed=0 power
    [ "$fw" = ok ] && coexist_board || { mark "coexist preflight FAILED"; return 1; }
    printf %s "$H/fw" >"$path" && [ "$(cat "$path")" = "$H/fw" ] ||
        { mark "coexist firmware path FAILED"; return 1; }
    mark "coexist loading msm_kgsl.ko"
    coexist_exec insmod insmod "$H/msm_kgsl.ko" houji_skip_snapshot=1 || return 1
    while [ ! -c /dev/kgsl-3d0 ] && [ "$elapsed" -lt 5 ]; do sleep 1; elapsed=$((elapsed+1)); done
    [ -c /dev/kgsl-3d0 ] || { mark "coexist no KGSL device FAILED"; return 1; }
    kill -0 "$kms_pid" 2>/dev/null || { mark "coexist KMS lost before open FAILED"; return 1; }
    mark "coexist KGSL open START"
    coexist_exec open "$H/kgsltest" open || return 1
    sleep 3
    power=$(dmesg | coexist_power)
    mark "coexist power starts total failed $power"
    echo "$power" | grep -Eq '^1 [1-9][0-9]* 0$' || { mark "coexist GPU power FAILED"; return 1; }
    grep -Fxq 'KGSL-TEST: close device: ok' "$G" || { mark "coexist no close record FAILED"; return 1; }
}

# The first round must have used two imported, linear N3 framebuffers
# before we do anything with KGSL. Revalidate the full log after phase 2.
coexist_series() {
    awk -v expected="$1" -v card="$handoff_card" '
        function step(i) { if (i != ++n) bad++ }
        /^KMS-TEST: \/dev\/dri\/card[0-9]+ is msm_drm/ {
            if (n || ++cards != 1 || $0 != "KMS-TEST: /dev/dri/" card " is msm_drm") bad++
        }
        /^KMS-TEST: DMABUF CPU writes to qcom,system, linear XR24 1200x2670 pitch=4800 bytes=12816384$/ { step(1) }
        /^KMS-TEST: [0-9]+ DMABUF allocate$/ { step(n == 1 ? 2 : 5) }
        /^KMS-TEST: [0-9]+ DMABUF import PRIME$/ { step(n == 2 ? 3 : 6) }
        /^KMS-TEST: [0-9]+ DMABUF add linear framebuffer$/ { step(n == 3 ? 4 : 7) }
        /^KMS-TEST: PRIME two qcom,system framebuffers ready$/ { step(8) }
        /^KMS-TEST: XR24 pitch=4800,4800 bars: / { step(9) }
        /^KMS-TEST: ATOMIC TEST_ONLY ok primary XR24 full frame$/ { step(10); next }
        /^KMS-TEST: ATOMIC modeset complete, nonblocking flips with OUT_FENCE_PTR$/ { step(11); next }
        /^KMS-TEST: COEXIST FORWARD$/ { step(12) }
        /^KMS-TEST: 240 flips in / { step(n == 12 ? 13 : 18) }
        /^KMS-TEST: ATOMIC verified commits=240 sync_files=240 matching_events=240$/ { step(14); next }
        /^KMS-TEST: COEXIST READY$/ { step(15) }
        /^KGSL-TEST: close device: ok$/ { step(16) }
        /^KMS-TEST: COEXIST REVERSE$/ { step(17) }
        /^KMS-TEST: ATOMIC verified commits=480 sync_files=480 matching_events=480$/ { step(19); next }
        /^KMS-TEST: COEXIST PASSED$/ { step(20) }
        /^KMS-TEST: (ATOMIC|SETCRTC)/ { bad++ }
        END { exit (cards != 1 || n != expected || bad) }
    ' "$G"
}

coexist_resume() {
    coexist_series 15 || { mark "coexist PRIME sequence FAILED"; return 1; }
    dmesg | display_rd_ok 240 || { mark "coexist forward RD_PTR FAILED"; return 1; }
    mark "coexist forward complete"
    coexist_gpu || return 1
    if grep -Fxq 'KMS-TEST: COEXIST REVERSE' "$G" || ! kill -USR1 "$kms_pid" 2>/dev/null; then
        mark "coexist resume failed"; return 1
    fi
}

# Keep the diagnostic image visible on a failed precondition, just as on
# success. A waiter left in READY would close DRM after its 180 s deadline,
# possibly after the report had already been copied. Never resume on failure.
coexist_hold_failure() {
    local elapsed=0
    if ! grep -Fxq 'KMS-TEST: COEXIST REVERSE' "$G" &&
       kill -0 "$kms_pid" 2>/dev/null && kill -USR2 "$kms_pid" 2>/dev/null; then
        while [ "$elapsed" -lt 4 ]; do
            grep -Fxq 'KMS-TEST: COEXIST HOLD after supervisor FAILED' "$G" && return 0
            sleep 1; elapsed=$((elapsed+1))
        done
    fi
    mark "coexist failure hold unconfirmed"
}

coexist_rounds() {
    local kms_pid
    mark "starting kmstest RD_PTR v1"
    mark "coexist KMS start PRIME ATOMIC"
    if [ "$coexist_mode" = --coexist-fences ]; then
        mark "private trial v1"
    fi
    "$H/kmstest" "$coexist_mode" >>"$G" 2>&1 & kms_pid=$!
    coexist_wait READY || return 1
    coexist_resume || { coexist_hold_failure; return 1; }
    if [ "$coexist_mode" = --coexist-fences ]; then
        private_trial || return 1
    fi
    coexist_wait PASSED || return 1
    coexist_series 20 || { mark "coexist sequence FAILED"; return 1; }
    dmesg | display_rd_ok 480 || { mark "coexist reverse RD_PTR FAILED"; return 1; }
    mark "coexist reverse complete"
}
display_test() {
    local rc=0 handoff_card=
    [ "$fw" = ok ] && coexist_board || { mark "coexist preflight FAILED"; return 1; }
    coexist_handoff || return 1
    coexist_rounds || rc=$?
    state "after the test"
    [ -z "$hung" ] && return "$rc"
    return 1
}
