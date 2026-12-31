# 由诊断 init 载入（文件名沿用 gpu.sh，变量名也沿用）：不启动 HyperOS，首次用高通显示驱动点屏。
# 状态 $gpu：review 有上次测试的记录 / ready 等按键 / done 结束。驱动不能卸载，每次开机只能测一次
H=/houji; G=/tmp/gpu.txt; fw=none
mark() { echo "<0>HOUJI-SDE: $*" >/dev/kmsg; echo "HOUJI-SDE $(cut -d' ' -f1 /proc/uptime) $*" >/dev/pmsg0 2>/dev/null; echo "== $(cut -d' ' -f1 /proc/uptime) $*" >>$G; }
gpu_boot() { gpu=ready; hung=; : >$G; grep -qs 'HOUJI-SDE' /sys/fs/pstore/* && gpu=review; }
gpu_selftest() { # 只在 QEMU 中运行；再核对一次身份，读不到型号时绝不加载驱动
    [ "$model" = linux,dummy-virt ] || { echo "HOUJI-INIT: sde self test skipped on $model"; return; }
    # 没有显示节点时应以“没有设备”拒绝，说明版本、符号和接口校验都已通过
    echo "HOUJI-INIT: sde module: $(insmod $H/msm_drm.ko 2>&1)"
    $H/kmstest; echo "HOUJI-INIT: sde kmstest without a display returns $?"
    state test; gpu_help; mark "self test"; [ -z "$hung" ] && grep -q 'self test' $G && echo "HOUJI-INIT: gpu marks ok"
}
limited() { # 秒数 命令...：在后台运行，超时就放弃等待。卡在内核里的进程杀不掉，但不会拖住这里
    s=$1; shift; "$@" & w=$!; j=0; while kill -0 $w 2>/dev/null && [ $j -lt $s ]; do sleep 1; j=$((j+1)); done
    kill -0 $w 2>/dev/null && { kill -9 $w 2>/dev/null; return 124; }; wait $w
}
hang() { # 之后诊断 init 的定时刷新也不能再碰驱动：改用不读驱动状态的版本
    hung=1; echo w >/proc/sysrq-trigger; mark "$1 HANGS"
    summary() { echo " The display driver hangs, see the files on the HOUJI73 drive"; }; make_disk() { small_disk; }
}
state() { [ -n "$hung" ] && return; gpu_state "$1" >/tmp/st.txt 2>&1 & st=$!; j=0; while kill -0 $st 2>/dev/null && [ $j -lt 8 ]; do sleep 1; j=$((j+1)); done; cat /tmp/st.txt >>$G; kill -0 $st 2>/dev/null && hang "reading the state"; }
gpu_state() {
    echo "-- state: $1"
    grep -iE 'mdss|mmcx|disp|sde' /sys/kernel/debug/pm_genpd/pm_genpd_summary
    grep -iE 'disp_cc|gcc_disp|phy_pll' /sys/kernel/debug/clk/clk_summary | cut -c1-110
    grep -iE 'vreg_l(11b|13b|2g|1i|3i)|panel' /sys/kernel/debug/regulator/regulator_summary
    for f in /sys/kernel/debug/device_component/*; do [ -f $f ] && { echo "$f"; cat $f; }; done
    grep -iE 'msm|mdss|dsi|sde' /proc/interrupts; ls -l /dev/dri /sys/bus/platform/drivers/msm_drm /sys/bus/platform/drivers/msm-mdss 2>&1
}
console_off() { echo 0 >$1/bind; [ "$(cat $1/bind)" = 0 ]; }
release_display() { # 让自带驱动关屏并交出硬件
    ls /dev/dri/card* >/dev/null 2>&1 || { mark "the upstream display driver did not start, not touching it"; return 1; }
    for v in /sys/class/vtconsole/vtcon*; do grep -q 'frame buffer' $v/name && { mark "unbinding the text console"; limited 10 console_off $v; case $? in 0) ;; 124) hang "the text console"; return 1;; *) mark "the text console is still bound"; return 1;; esac; }; done
    d=ae00000.display-subsystem; p=/sys/bus/platform/drivers/msm-mdss
    [ -e $p/$d ] || { mark "$d is not bound to msm-mdss"; ls /sys/bus/platform/drivers/msm-mdss >>$G 2>&1; return 1; }
    mark "unbinding the upstream display driver"; echo $d >$p/unbind & u=$!; i=0
    while kill -0 $u 2>/dev/null && [ $i -lt 20 ]; do sleep 1; i=$((i+1)); done
    kill -0 $u 2>/dev/null && { hang "unbinding"; return 1; }
    [ -e $p/$d ] && { mark "still bound"; return 1; }
    ls /dev/dri/card* >/dev/null 2>&1 && { mark "a display device is left"; ls -l /dev/dri >>$G; return 1; }
    mark "upstream display driver released the hardware"
}
display_test() {
    state before; [ -z "$hung" ] && release_display || return 1
    sleep 1; state released; [ -z "$hung" ] || return 1
    mark "loading msm_drm.ko"; insmod $H/msm_drm.ko >>$G 2>&1 & m=$!; i=0
    while kill -0 $m 2>/dev/null && [ $i -lt 40 ]; do sleep 1; i=$((i+1)); done
    kill -0 $m 2>/dev/null && { hang insmod; return 1; }
    wait $m; r=$?; mark "insmod returned $r"; [ $r = 0 ] || return 1
    i=0; while ! ls /dev/dri/card* >/dev/null 2>&1 && [ $i -lt 20 ]; do sleep 1; i=$((i+1)); done
    state "vendor driver loaded"; [ -z "$hung" ] || return 1
    ls /dev/dri/card* >/dev/null 2>&1 || { mark "no display device appeared"; cat /sys/kernel/debug/devices_deferred >>$G; return 1; }
    mark "starting kmstest"; $H/kmstest >/tmp/kms.txt 2>&1 & k=$!; i=0
    # 通过后程序会一直保持画面，失败则退出
    while kill -0 $k 2>/dev/null && ! grep -q 'KMS-TEST: PASSED' /tmp/kms.txt && [ $i -lt 60 ]; do sleep 1; i=$((i+1)); done
    # 只判定一次：没有按时通过就先终止、定为失败，再收集日志，迟到的“通过”不算数
    ok=1; if grep -q 'KMS-TEST: PASSED' /tmp/kms.txt; then ok=0; elif kill -0 $k 2>/dev/null; then kill -9 $k; hang kmstest; fi
    cat /tmp/kms.txt >>$G
    state "after the test"; [ -z "$hung" ] && return $ok; return 1
}
gpu_key() {
    case $gpu in
    review) for f in /sys/fs/pstore/*; do grep -q HOUJI-SDE "$f" && rm -f "$f"; done; gpu=ready;;
    ready)
        printf '\033[2J\033[H\n\n DISPLAY TEST\n\n The text will disappear now.\n\n Colour bars with a moving white line = it works.\n Black for 3 minutes = it does not. Either way:\n copy all files from the HOUJI73 drive, then hold\n Power + Volume Down to reach fastboot.\n'; sleep 6
        echo "7 4 1 7" >/proc/sys/kernel/printk; mark "display test START $(uname -r)"
        if display_test; then result="driver PASSED, look at the panel"; else result="display test FAILED"; fi; mark "$result"; gpu=done
        # 驱动卡死时，收集完整报告的过程也可能卡住：限时，超时就只导出已有的文字日志
        # 旧的导出盘先删掉，免得生成失败时把上一份报告当成结果
        mode=; echo "" >$g/UDC 2>/dev/null; rm -f /tmp/disk.img; [ -n "$hung" ] || limited 60 make_disk || { [ $? = 124 ] && hang "the full report"; rm -f /tmp/disk.img; }
        [ -s /tmp/disk.img ] && [ -z "$hung" ] || { mark "only the text logs are saved"; limited 40 small_disk; }
        [ -s /tmp/disk.img ] && usb_start disk && mode=disk;;
    esac
}
small_disk() { # 不读任何驱动状态；用新的文件名和挂载点，避开可能卡住的旧任务
    { cat $G; echo "=== dmesg"; dmesg; } | redact | sed 's/$/\r/' >/tmp/small.txt; mkdir -p /tmp/m
    dd if=/dev/zero of=/tmp/small.img bs=1M count=16 2>/dev/null && mkfs.vfat -n HOUJI73 /tmp/small.img >/dev/null && mount -t vfat -o loop /tmp/small.img /tmp/m || return 1
    cp /tmp/small.txt /tmp/m/report.txt || { umount /tmp/m; return 1; }; for f in /sys/fs/pstore/*; do [ -f "$f" ] && redact <"$f" >"/tmp/m/${f##*/}.txt"; done; umount /tmp/m || return 1; rm -f /tmp/disk.img; mv /tmp/small.img /tmp/disk.img
}
last_steps() { l=$(cat /sys/fs/pstore/console-* 2>/dev/null | grep -E 'HOUJI-SDE|KMS-TEST' | tail -n 4); [ -n "$l" ] || l=$(cat /sys/fs/pstore/pmsg-* 2>/dev/null | grep HOUJI-SDE | tail -n 4); echo "$l" | sed -E 's/\[ *T?[0-9]+\]//; s/^/ /' | cut -c1-72; }
gpu_help() {
    echo " last result: ${result:-none}"
    case $gpu in
    review) echo " Logs of the previous display test were found. It ended at:"; last_steps; echo " 1. Copy ALL files from the HOUJI73 drive to the PC first"; echo " 2. Volume Up: delete the old record and unlock the test";;
    ready) echo " Volume Up: start the display test";;
    done) echo " Finished. Copy all files to the PC, then restore the phone";;
    esac
}
