#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the real diagnostic shell in an isolated tree, with fake device IO."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

diag = Path(__file__).resolve().parents[1] / "diag"
shell = Path(os.environ["ProgramFiles"]) / "Git/bin/bash.exe" if os.name == "nt" else shutil.which("sh")
cases = {
    "success": "coexist reverse complete",
    "bad_fw": "coexist firmware check FAILED",
    "wrong_board": "coexist board check FAILED",
    "old_soc": "coexist board check FAILED",
    "old_usb": "coexist board check FAILED",
    "missing_script": "coexist early script check FAILED",
    "lost_script": "coexist early script check FAILED",
    "early_board": "coexist handoff returned 1",
    "early_fail": "coexist handoff returned 2",
    "early_timeout": "coexist handoff HANGS",
    "early_outer_timeout": "coexist handoff HANGS",
    "early_no_ready": "coexist handoff sequence FAILED",
    "early_duplicate": "coexist handoff sequence FAILED",
    "early_order": "coexist handoff sequence FAILED",
    "early_mode": "coexist handoff sequence FAILED",
    "early_ordermiss": "coexist handoff sequence FAILED",
    "prime_wrong_card": "coexist PRIME sequence FAILED",
    "prime_missing_card": "coexist PRIME sequence FAILED",
    "prime_duplicate_card": "coexist PRIME sequence FAILED",
    "existing_kgsl": "coexist board check FAILED",
    "review": "saved previous report",
    "kms_exit": "kmstest exited",
    "kms_wait": "coexist READY HANGS",
    "kms_dupe": "inconsistent kmstest log",
    "prime_missing": "coexist PRIME sequence FAILED",
    "prime_one": "coexist PRIME sequence FAILED",
    "prime_dupe": "coexist PRIME sequence FAILED",
    "prime_pitch": "coexist PRIME sequence FAILED",
    "prime_order": "coexist PRIME sequence FAILED",
    "prime_legacy": "coexist PRIME sequence FAILED",
    "prime_test_missing": "coexist PRIME sequence FAILED",
    "prime_modeset_missing": "coexist PRIME sequence FAILED",
    "prime_test_late": "coexist PRIME sequence FAILED",
    "prime_no_sync": "coexist PRIME sequence FAILED",
    "prime_bad_sync": "coexist PRIME sequence FAILED",
    "prime_early_sync": "coexist PRIME sequence FAILED",
    "prime_extra_sync": "coexist PRIME sequence FAILED",
    "rd_timeout": "coexist forward RD_PTR FAILED",
    "rd_missing": "coexist forward RD_PTR FAILED",
    "rd_encoder": "coexist forward RD_PTR FAILED",
    "rd_gap": "coexist forward RD_PTR FAILED",
    "rd_reset": "coexist forward RD_PTR FAILED",
    "rd_early": "coexist forward RD_PTR FAILED",
    "rd_second": "coexist reverse RD_PTR FAILED",
    "rd_fault": "coexist reverse RD_PTR FAILED",
    "kms_lost": "KMS lost before open",
    "insmod_error": "coexist insmod returned 2",
    "insmod_hang": "coexist insmod HANGS",
    "no_card": "no KGSL device",
    "open_error": "coexist open returned 3",
    "open_hang": "coexist open HANGS",
    "no_start": "coexist GPU power FAILED",
    "no_power": "coexist GPU power FAILED",
    "two_starts": "coexist GPU power FAILED",
    "bad_power": "coexist GPU power FAILED",
    "no_close": "coexist no close record FAILED",
    "too_early": "coexist resume failed",
    "no_signal": "coexist resume failed",
    "no_reverse": "coexist PASSED HANGS",
    "second_exit": "kmstest exited",
    "dupe_reverse": "coexist sequence FAILED",
    "no_flips": "coexist sequence FAILED",
    "reverse_no_sync": "coexist sequence FAILED",
    "reverse_old_sync": "coexist sequence FAILED",
    "reverse_bad_sync": "coexist sequence FAILED",
    "reverse_late_sync": "coexist sequence FAILED",
    "kms_failed": "inconsistent kmstest log",
}

harness = r'''
. ./houji/gpu.sh
touch_signal() { [ "$name" = success ] || exit 66; echo "window check" >>"$G"; }
H="$PWD/houji"; G="$PWD/tmp/log"; model="Xiaomi 14"
sleep() { :; }
state() { [ -z "$hung" ] || return; echo "read state" >>"$G"; }
mark() { echo "HOUJI-SDE: $*" >>"$G"; }
test_mode="KMS-TEST: ATOMIC TEST_ONLY ok primary XR24 full frame"
first_sync="KMS-TEST: ATOMIC verified commits=240 sync_files=240 matching_events=240"
last_sync="KMS-TEST: ATOMIC verified commits=480 sync_files=480 matching_events=480"
hang() { hung=1; mark "$1 HANGS"; }
display_prepare() { exit 71; }
dmesg() {
    echo "HOUJI-RD: timeout older"
    echo "HOUJI-SDE: starting kmstest RD_PTR v1"
    [ "$name" != rd_timeout ] || echo "HOUJI-RD: timeout"
    for n in 1 2 3 4 60 120 180 240; do
        [ "$name:$n" != rd_gap:60 ] || continue
        [ "$name:$n" != rd_missing:240 ] || continue
        enc=1; base=$((n-1))
        [ "$name:$n" != rd_encoder:120 ] || enc=2
        [ "$name:$n" != rd_reset:240 ] || base=0
        echo "HOUJI-RD: enc=$enc n=$n base=$base wr=$base end=$((base+1)) us=5 waits=$n max_us=5 timeouts=0"
    done
    if [ "$stage" = second ] || [ "$name" = rd_early ]; then
        [ "$name" != rd_fault ] || echo "HOUJI-RD: enc=1 n=420 base=1 wr=1 end=1 us=3001 waits=8 max_us=3001 timeouts=1"
        for n in 300 360 420 480; do
            [ "$name:$n" != rd_second:480 ] || continue
            base=$((n+131))
            echo "HOUJI-RD: enc=1 n=$n base=$base wr=$((base+1)) end=$((base+1)) us=0 waits=240 max_us=5 timeouts=0"
        done
    fi
    echo "KGSL-STEP: GPU power off returned -1"
    [ "$name" = no_start ] || echo "HOUJI-SDE: coexist KGSL open START"
    [ "$name" != two_starts ] || echo "HOUJI-SDE: coexist KGSL open START"
    [ "$name" != no_power ] || return
    echo "KGSL-STEP: GPU power off returned 0"
    [ "$name" != bad_power ] || echo "KGSL-STEP: GPU power off returned -5"
}
limited() {
    if [ "$1" = 135 ]; then
        [ "$#" = 5 ] && [ "$2" = env ] && [ "$3" = HOUJI_SDE_DIAG=1 ] &&
            [ "$4" = /bin/sh ] && [ "$5" = "$H/sde-handoff.sh" ] || exit 72
        echo "HOUJI-SDE-EARLY: start board"
        if [ "$name" = early_board ]; then echo "HOUJI-SDE-EARLY: FAILED board rc=1"; return 1; fi
        echo "HOUJI-SDE-EARLY: start upstream"
        echo "HOUJI-SDE-EARLY: upstream card3-DSI-1"
        echo "HOUJI-SDE-EARLY: start console"
        [ "$name" != early_order ] || echo "HOUJI-SDE-EARLY: start release"
        echo "HOUJI-SDE-EARLY: start unbind"
        case "$name" in
            early_outer_timeout) return 124 ;;
            early_timeout) echo "HOUJI-SDE-EARLY: TIMEOUT unbind"; return 124 ;;
            early_order) ;;
            *) echo "HOUJI-SDE-EARLY: start release" ;;
        esac
        [ "$name" = early_ordermiss ] || echo "HOUJI-SDE-EARLY: start insmod"
        echo "HOUJI-SDE-EARLY: start vendor"
        ready="HOUJI-SDE-EARLY: READY msm_drm card2-DSI-1 connected 1200x2670"
        case "$name" in
            early_no_ready) return 0 ;;
            early_mode) ready="HOUJI-SDE-EARLY: READY msm_drm card2-DSI-1 connected 1200x2680" ;;
            early_duplicate) echo "$ready" ;;
        esac
        echo "$ready"
        [ "$name" != early_fail ] || return 2
        return 0
    fi
    if [ "$2" = small_disk ]; then
        [ "$1" = 40 ] && [ -n "$hung" ] || exit 73
        mark "limited report"; return 0
    fi
    [ "$1" = 40 ] || exit 51
    case "$2" in
        insmod)
            [ "$3" = "$H/msm_kgsl.ko" ] && [ "$4" = houji_skip_snapshot=1 ] || exit 52
            case "$name" in
                insmod_error) return 2;; insmod_hang) return 124;;
                no_card) return 0;;
            esac
            : >dev/kgsl-3d0;;
        "$H/kgsltest")
            [ "$3" = open ] && [ "$#" = 3 ] || exit 53
            case "$name" in
                open_error) return 3;; open_hang) return 124;;
                no_close) return 0;;
                too_early) echo "KMS-TEST: COEXIST REVERSE";;
            esac
            echo "KGSL-TEST: close device: ok";;
        *) exit 54;;
    esac
}
# Use deterministic fake signals. No host processes receive them.
kill() {
    case "$1" in
        -0)
            case "$name:$stage" in
                kms_exit:*|second_exit:second|kms_lost:loaded) return 1;;
                kms_wait:*) return 0;;
            esac
            if [ "$stage" = first ]; then
                {
                    case "$name" in
                        prime_wrong_card) echo "KMS-TEST: /dev/dri/card3 is msm_drm" ;;
                        prime_missing_card) ;;
                        *) echo "KMS-TEST: /dev/dri/card2 is msm_drm" ;;
                    esac
                    [ "$name" != prime_duplicate_card ] || echo "KMS-TEST: /dev/dri/card2 is msm_drm"
                    echo "KMS-TEST: DMABUF CPU writes to qcom,system, linear XR24 1200x2670 pitch=4800 bytes=12816384"
                    for j in 5 8; do
                        echo "KMS-TEST: $j DMABUF allocate"
                        if [ "$name" != prime_one ] || [ "$j" = 5 ]; then
                            echo "KMS-TEST: $((j+1)) DMABUF import PRIME"
                        fi
                        echo "KMS-TEST: $((j+2)) DMABUF add linear framebuffer"
                    done
                    msg="KMS-TEST: PRIME two qcom,system framebuffers ready"
                    case "$name" in
                        prime_missing|prime_order) :;;
                        prime_dupe) echo "$msg"; echo "$msg";;
                        *) echo "$msg";;
                    esac
                    pitch=4800
                    [ "$name" != prime_pitch ] || pitch=4864
                    echo "KMS-TEST: XR24 pitch=$pitch,$pitch bars: white yellow cyan green magenta red blue dark-grey"
                    [ "$name" != prime_order ] || echo "$msg"
                    [ "$name" != prime_legacy ] || echo "KMS-TEST: SETCRTC returned, unexpected"
                    case "$name" in prime_test_missing|prime_test_late) ;; *) echo "$test_mode";; esac
                    [ "$name" = prime_modeset_missing ] ||
                        echo "KMS-TEST: ATOMIC modeset complete, nonblocking flips with OUT_FENCE_PTR"
                    [ "$name" != prime_test_late ] || echo "$test_mode"
                } >>"$G"
                echo "KMS-TEST: COEXIST FORWARD" >>"$G"
                [ "$name" != prime_early_sync ] || echo "$first_sync" >>"$G"
                echo "KMS-TEST: 240 flips in 2.00 s, vblank counter moved by 240" >>"$G"
                case "$name" in
                    prime_no_sync|prime_early_sync) ;;
                    prime_bad_sync) echo "KMS-TEST: ATOMIC verified commits=240 sync_files=239 matching_events=240";;
                    prime_extra_sync) echo "$first_sync"; echo "$first_sync";;
                    *) echo "$first_sync";;
                esac >>"$G"
                echo "KMS-TEST: COEXIST READY" >>"$G"
                [ "$name" != kms_dupe ] || echo "KMS-TEST: COEXIST READY" >>"$G"
                stage=held
            elif [ -f dev/kgsl-3d0 ] && [ "$name" = kms_lost ]; then
                return 1
            fi;;
        -USR2)
            [ "$stage" = held ] || exit 58
            echo "KMS-TEST: COEXIST HOLD after supervisor FAILED" >>"$G";;
        -USR1)
            [ "$name" != no_signal ] || return 1
            [ "$stage" = held ] && grep -q 'coexist power starts total failed 1 1 0' "$G" || exit 56
            stage=second
            [ "$name" != no_reverse ] || return 0
            echo "KMS-TEST: COEXIST REVERSE" >>"$G"
            [ "$name" != dupe_reverse ] || echo "KMS-TEST: COEXIST REVERSE" >>"$G"
            [ "$name" = no_flips ] || echo "KMS-TEST: 240 flips in 2.00 s, vblank counter moved by 240" >>"$G"
            [ "$name" != kms_failed ] || echo "KMS-TEST: flip 36 FAILED" >>"$G"
            case "$name" in
                reverse_no_sync|reverse_late_sync) ;;
                reverse_old_sync) echo "$first_sync";;
                reverse_bad_sync) echo "KMS-TEST: ATOMIC verified commits=480 sync_files=480 matching_events=4800";;
                *) echo "$last_sync";;
            esac >>"$G"
            echo "KMS-TEST: COEXIST PASSED" >>"$G"
            [ "$name" != reverse_late_sync ] || echo "$last_sync" >>"$G";;
        -9) :;;
        *) exit 57;;
    esac
    return 0
}

for name in "$@"; do
    : >sys/fs/pstore/previous
    rm -f dev/kgsl-3d0 sys/firmware/devicetree/base/soc@0 sys/firmware/devicetree/base/soc/usb@a600000
    printf 'disabled\000' >sys/firmware/devicetree/base/soc/gpu@3d00000/status
    echo 'exit 1' >houji/sde-handoff.sh
    printf 'test' >houji/fw/synthetic
    case "$name" in
        review) echo "HOUJI-SDE" >sys/fs/pstore/previous;;
        bad_fw) echo other >houji/fw/synthetic;;
        existing_kgsl) : >dev/kgsl-3d0;;
        wrong_board) echo okay >sys/firmware/devicetree/base/soc/gpu@3d00000/status;;
        old_soc) : >sys/firmware/devicetree/base/soc@0;;
        old_usb) : >sys/firmware/devicetree/base/soc/usb@a600000;;
        missing_script) rm houji/sde-handoff.sh;;
    esac
    result=; stage=first; gpu_boot
    rc=1
    case "$gpu" in
        ready)
            if [ "$name" = success ]; then
                cp houji/kmstest houji/tcmtest && chmod +x houji/tcmtest || exit 66
                before_display
                rm houji/tcmtest
            elif [ "$name" = rd_missing ]; then
                before_display
            fi
            if [ "$name" = lost_script ]; then rm houji/sde-handoff.sh; fi
            display_test; rc=$?; wait
            [ -z "$hung" ] || display_disk;;
        done) ! grep -q prepare "$G" || exit 62;;
        review) mark "saved previous report";;
        *) exit 63;;
    esac
    echo "CASE $name $rc"
    cat "$G"
done
'''

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    soc = root / "sys/firmware/devicetree/base/soc"
    for sub in ["houji/fw", "tmp", "sys/fs/pstore", "sys/module/firmware_class/parameters",
                "dev", soc / "dwc3@a600000", soc / "gpu@3d00000", soc / "gmu@3d6a000",
                soc / "qcom,kgsl-3d0@3d00000"]:
        (root / sub).mkdir(parents=True)
    for src, dst in [("display.sh", "display.sh"), ("coexist.sh", "gpu.sh"), ("touch.sh", "touch.sh")]:
        s = (diag / src).read_text(encoding="utf-8")
        s = re.sub(r"(?<![\w.\\])/(tmp|sys|dev(?!/dri)|proc|run|mnt|houji|config)\b", r"./\1", s)
        s = s.replace("-c ./dev/kgsl-3d0", "-f ./dev/kgsl-3d0")
        (root / "houji" / dst).write_bytes(s.encode())
    (soc / "gmu@3d6a000/status").write_bytes(b"disabled\0")
    (soc / "qcom,kgsl-3d0@3d00000/compatible").write_bytes(b"qcom,adreno-gpu-gen7-9-1\0qcom,kgsl-3d0\0")
    (root / "houji/fw.sha256").write_bytes((hashlib.sha256(b"test").hexdigest() + "  synthetic\n").encode())
    (root / "houji/kmstest").write_bytes(b'#!/bin/sh\n[ "$1" = --coexist-prime ] || echo "KMS-TEST: args FAILED"\n')
    (root / "houji/kmstest").chmod(0o755)
    (root / "test.sh").write_bytes(harness.encode())
    # Git Bash starts a Windows process for every external applet in the replay.
    result = subprocess.run([shell, "test.sh", *cases], cwd=root, text=True, capture_output=True,
                            timeout=240 if os.name == "nt" else 90,
                            env={**os.environ, "BASH_ENV": "", "LC_ALL": "C"})
    if result.returncode or result.stderr:
        raise ValueError((result.returncode, result.stderr, result.stdout[-500:]))
    seen = []
    for block in result.stdout.split("CASE ")[1:]:
        first, _, output = block.partition("\n")
        case, rc = first.split()
        seen.append(case)
        assert cases[case] in output and (rc == "0") == (case == "success"), (case, rc, output)
        if case == "success":
            assert (output.index("window check") < output.index("coexist handoff v1 /soc")
                    < output.index("HOUJI-SDE-EARLY: READY") < output.index("coexist handoff returned 0")
                    < output.index("coexist KMS start PRIME ATOMIC"))
        if case.startswith("early_") or case in ("missing_script", "lost_script", "old_soc", "old_usb"):
            assert "coexist KMS start" not in output and "loading msm_kgsl" not in output, output
        if case in ("early_timeout", "early_outer_timeout"):
            assert "limited report" in output and "read state" not in output, output
        if case == "rd_missing":
            assert output.index("TOUCH-TEST: unavailable") < output.index("coexist KMS start")
        if case != "success":
            assert "coexist reverse complete" not in output, (case, output)
        hold = case.startswith("prime_") or case in {
            "rd_timeout", "rd_missing", "rd_early", "rd_encoder", "rd_gap", "rd_reset",
            "insmod_error", "insmod_hang", "no_card",
            "open_error", "open_hang", "no_start", "no_power", "two_starts", "bad_power",
            "no_close", "no_signal"}
        assert output.count("KMS-TEST: COEXIST HOLD after supervisor FAILED") == int(hold), (case, output)
        if hold:
            assert "KMS-TEST: COEXIST REVERSE" not in output
        if case.startswith("prime_") or case in {"review", "bad_fw", "existing_kgsl", "wrong_board",
                                                 "kms_exit", "kms_wait", "kms_dupe",
                                                 "rd_timeout", "rd_missing", "rd_early",
                                                 "rd_encoder", "rd_gap", "rd_reset"}:
            assert "loading msm_kgsl" not in output
    assert seen == list(cases)
    print(f"PASS {len(seen)} combined KMS and KGSL shell replays")
