#!/bin/busybox sh
# SPDX-License-Identifier: GPL-2.0-only
# Run only as /init. All display files are ordinary files in this RAM image.
[ "$$" = 1 ] && [ -f /kmstest ] && [ -f /rounds.sh ] || exit 1
export PATH=/bin HOUJI_QEMU_STDOUT_ONLY=1
/bin/busybox mount -t proc proc /proc || exit 1
/bin/busybox --install -s /bin
chmod 755 /kmstest || exit 1
: >/private-ci
mkdir -p /sys/class/drm
ln -s /sys/bus/platform/drivers/msm_drm/ae00000.qcom,mdss_mdp/drm/card0 /sys/class/drm/card0
. /rounds.sh
. /private.sh

H="" G=/report handoff_card=card0
mark() {
    echo "HOUJI-SDE: $*" >>"$G"
    case "$*" in
        'starting kmstest RD_PTR v1') echo "HOUJI-SDE: $*" >/rd ;;
        'coexist forward complete') child=$kms_pid ;;
        'private baseline ready') : >/authorized ;;
    esac
}
hang() { echo "HANG $*"; }
dmesg() { cat /rd; }
coexist_gpu() { echo 'KGSL-TEST: close device: ok' >>"$G"; }

for test in normal stop; do
    echo "BEGIN $test"
    child=
    : >"$G"
    rm -f /authorized
    if [ "$test" = stop ]; then export ABORT_BASELINE=1; else unset ABORT_BASELINE; fi
    coexist_rounds
    rc=$?
    if [ "$test" = stop ]; then
        left=25
        while [ "$left" -gt 0 ] && ! grep -Fxq 'KMS-TEST: PRIVATE FAILED' "$G"; do
            sleep 0.1
            left=$((left-1))
        done
    fi
    cat "$G"
    if [ -n "$child" ] && kill -0 "$child" 2>/dev/null; then
        echo "E2E held"
        # The on-device program normally keeps the screen displayed.
        kill -TERM "$child"
        wait "$child" 2>/dev/null
        echo "E2E reaped $?"
    fi
    echo "END $test $rc"
    [ "$rc" = 0 ] || [ "$test" = stop ] || break
done
echo "FINISHED"
poweroff -f
