# 由诊断 init 载入：在不启动 HyperOS 的情况下首次启动 GPU。
# 状态 $gpu：review 有上次测试的记录 / ready 等按键 / stage2 第一阶段已通过 / done 结束
H=/houji; G=/tmp/gpu.txt
# 等级 0 会同步写进 ramoops；pmsg 是另一条独立的记录
mark() { echo "<0>HOUJI-GPU: $*" >/dev/kmsg; echo "HOUJI-GPU $(cut -d' ' -f1 /proc/uptime) $*" >/dev/pmsg0 2>/dev/null; echo "== $(cut -d' ' -f1 /proc/uptime) $*" >>$G; }
gpu_boot() {
    gpu=ready; : >$G; grep -qs 'HOUJI-GPU' /sys/fs/pstore/* && gpu=review
    (cd $H/fw && sha256sum -c $H/fw.sha256 2>/dev/null) >>$G && fw=ok || { fw=BAD; gpu=done; }
}
gpu_state() {
    echo "-- state: $1"
    for d in 3da0000.iommu 3da0000.qcom,kgsl-iommu 3d00000.qcom,kgsl-3d0; do for p in /sys/bus/platform/devices/$d/power; do
        [ -e $p/runtime_status ] && echo "$d $(cat $p/runtime_status) active $(cat $p/runtime_active_time)ms suspended $(cat $p/runtime_suspended_time)ms"; done; done
    grep -E 'gpu_c?x?g?x?_?gdsc|kgsl|3da0000' /sys/kernel/debug/pm_genpd/pm_genpd_summary
    grep -E ' gpu_cc|gcc_gpu|gcc_ddrss_gpu' /sys/kernel/debug/clk/clk_summary | cut -c1-110
    for f in gpu_model gpuclk reset_count pagefaults pwrscale; do [ -f /sys/class/kgsl/kgsl-3d0/$f ] && echo "$f: $(timeout 5 cat /sys/class/kgsl/kgsl-3d0/$f 2>&1 | head -c 400)"; done
}
run_test() { # 参数传给 kgsltest；超过 60 秒则记录卡住的位置并放弃等待
    run=$((${run:-0}+1)); mark "run #$run kgsltest $* starts"; $H/kgsltest "$@" >>$G 2>&1 & t=$!; i=0
    while kill -0 $t 2>/dev/null && [ $i -lt 60 ]; do sleep 1; i=$((i+1)); done
    if kill -0 $t 2>/dev/null; then echo w >/proc/sysrq-trigger; kill -9 $t; hung=1; mark "kgsltest $* HANGS"; return 99; fi
    wait $t; r=$?; mark "kgsltest $* returned $r"; return $r
}
stage1() {
    [ "$fw" = ok ] || return 1
    echo -n $H/fw >/sys/module/firmware_class/parameters/path; mark "firmware path $(cat /sys/module/firmware_class/parameters/path)"
    gpu_state "before the driver" >>$G 2>&1
    mark "loading msm_kgsl.ko"; insmod $H/msm_kgsl.ko houji_skip_snapshot=1 >>$G 2>&1; r=$?; mark "insmod returned $r"; [ $r = 0 ] || return 1
    i=0; while [ ! -e /dev/kgsl-3d0 ] && [ $i -lt 5 ]; do sleep 1; i=$((i+1)); done
    [ -c /dev/kgsl-3d0 ] || { mark "no /dev/kgsl-3d0"; return 1; }
    gpu_state "driver loaded" >>$G 2>&1
    run_test open || return 1; sleep 1; powered_off || return 1
    gpu_state "after close" >>$G 2>&1; sleep 3; gpu_state "3s later" >>$G 2>&1
}
powered_off() { # close 不会报告关电失败，要看驱动自己的记录
    # 只看本轮编号之后的记录：找不到本轮标记、没有记录或任一条非 0 都算失败
    r=$(dmesg | power_offs "$run"); mark "GPU power off: ${r% *} logged, ${r#* } failed"; [ "${r#* }" = 0 ] && [ "${r% *}" -gt 0 ]
}
power_offs() { awk -v m="HOUJI-GPU: run #$1 kgsltest " 'index($0, m) { on = 1 } on && /GPU power off returned / { n++; if ($NF != "0") b++ } END { print n + 0, b + 0 }'; }
stage2() { run_test 1 || return 1; sleep 3; powered_off || return 1; gpu_state "idle after one round" >>$G 2>&1; run_test 200 || return 1; sleep 3; powered_off || return 1; gpu_state "end" >>$G 2>&1; }
gpu_key() {
    case $gpu in
    review) for f in /sys/fs/pstore/*; do grep -q HOUJI-GPU "$f" && rm -f "$f"; done; gpu=ready;; # 屏幕已提示先复制日志
    ready|stage2)
        s=stage1; [ $gpu = stage2 ] && s=stage2
        printf '\033[2J\033[H\n\n GPU TEST %s\n\n' "$s"; cat /proc/sys/kernel/printk >/tmp/printk; echo "7 4 1 7" >/proc/sys/kernel/printk
        mark "$s START $(uname -r)"
        if $s; then mark "$s PASSED"; result="$s PASSED"; gpu=done; [ $s = stage1 ] && gpu=stage2; else mark "$s FAILED"; result="$s FAILED"; gpu=done; fi
        cat /tmp/printk >/proc/sys/kernel/printk
        # 出过故障时驱动会留下现场
        # 测试卡住时驱动可能仍持有锁，读现场会一起卡死，只导出已有日志
        [ -z "$hung" ] && [ -e /sys/class/kgsl/kgsl-3d0/snapshot/dump ] && timeout 20 head -c 8000000 /sys/class/kgsl/kgsl-3d0/snapshot/dump >/tmp/kgsl-snapshot.bin 2>/dev/null
        mode=; make_disk && usb_start disk && mode=disk;; # 失败时主循环会继续重试
    esac
}
last_steps() { # 上次停在哪里：优先看内核日志，没有才看 pmsg
    l=$(cat /sys/fs/pstore/console-* 2>/dev/null | grep -E 'KGSL-ST|HOUJI-GPU' | tail -n 4); [ -n "$l" ] || l=$(cat /sys/fs/pstore/pmsg-* 2>/dev/null | grep HOUJI-GPU | tail -n 4)
    echo "$l" | sed -E 's/\[ *T?[0-9]+\]//; s/^/ /' | cut -c1-72
}
gpu_help() {
    echo " GPU firmware: $fw    last result: ${result:-none}"
    case $gpu in
    review) echo " Logs of the previous GPU test were found. It ended at:"; last_steps; echo " 1. Copy ALL files from the HOUJI73 drive to the PC first"; echo " 2. Volume Up: delete the old record and unlock the test";;
    ready) echo " Volume Up: start the GPU once (stage 1)";;
    stage2) echo " Copy all files to the PC, then"; echo " Volume Up: let the GPU write memory (stage 2)";;
    done) echo " Finished. Copy all files to the PC, then restore the phone";;
    esac
}
gpu_selftest() { # 只在 QEMU 中运行
    echo "HOUJI-INIT: gpu firmware $fw state $gpu"; echo -n /houji/fw >/sys/module/firmware_class/parameters/path
    insmod /houji/msm_kgsl.ko && echo "HOUJI-INIT: gpu driver loads"; /houji/kgsltest open; echo "HOUJI-INIT: gpu test without a GPU returns $?"
    cat /tmp/gpu.txt; gpu_state test >/dev/null 2>&1; gpu_help; mark "self test"; grep -q 'self test' /tmp/gpu.txt && echo "HOUJI-INIT: gpu marks ok"
}
