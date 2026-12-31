# 由诊断 init 载入（文件名沿用 gpu.sh，变量名也沿用）：不启动 HyperOS，首次用高通显示驱动点屏。
# 状态 $gpu：review 有上次测试的记录 / ready 等按键 / done 结束。驱动不能卸载，每次开机只能测一次
H=/houji; G=/tmp/gpu.txt; fw=none
test_title='DISPLAY TEST'
test_help='Watch the white line. Touch is not tested.'
test_pass='KMS events PASSED, panel requires visual confirmation'
mark() { echo "<0>HOUJI-SDE: $*" >/dev/kmsg; echo "HOUJI-SDE $(cut -d' ' -f1 /proc/uptime) $*" >/dev/pmsg0 2>/dev/null; echo "== $(cut -d' ' -f1 /proc/uptime) $*" >>$G; }
gpu_boot() { display_boot; }
display_boot() { gpu=ready; hung=; : >$G; grep -qs 'HOUJI-SDE' /sys/fs/pstore/* && gpu=review; }
gpu_selftest() { display_selftest; }
display_selftest() { # 只在 QEMU 中运行；再核对一次身份，读不到型号时绝不加载驱动
    [ "$model" = linux,dummy-virt ] || { echo "HOUJI-INIT: sde self test skipped on $model"; return; }
    # 没有显示节点时应以“没有设备”拒绝，说明版本、符号和接口校验都已通过
    echo "HOUJI-INIT: sde module: $(insmod $H/msm_drm.ko 2>&1)"
    # QEMU 把内核和用户态输出接在同一串口，重复的 printk 会插入返回码行。
    local rc=0
    HOUJI_QEMU_STDOUT_ONLY=1 "$H/kmstest" || rc=$?
    printf 'HOUJI-INIT: sde kmstest without a display returns %d\n' "$rc"
    state test; gpu_help; mark "self test"; [ -z "$hung" ] && grep -q 'self test' $G && echo "HOUJI-INIT: gpu marks ok"
}
limited() { # 秒数 命令...：在后台运行，超时就放弃等待。卡在内核里的进程杀不掉，但不会拖住这里
    s=$1; shift; "$@" & w=$!; j=0; while kill -0 $w 2>/dev/null && [ $j -lt $s ]; do sleep 1; j=$((j+1)); done
    kill -0 $w 2>/dev/null && { kill -9 $w 2>/dev/null; return 124; }; wait $w
}
hang() { # 之后诊断 init 的定时刷新也不能再碰驱动：改用不读驱动状态的版本
    hung=1; echo w >/proc/sysrq-trigger; mark "$1 HANGS"
    summary() { echo " The display driver hangs, see the files on the HOUJI73 drive"; }
}
state() { [ -n "$hung" ] && return; gpu_state "$1" >/tmp/st.txt 2>&1 & st=$!; j=0; while kill -0 $st 2>/dev/null && [ $j -lt 8 ]; do sleep 1; j=$((j+1)); done; cat /tmp/st.txt >>$G; kill -0 $st 2>/dev/null && hang "reading the state"; }
gpu_state() {
    echo "-- state: $1"
    display_bindings # 保存各子驱动的绑定关系，后面的 debugfs 读取可能挂起
    grep -iE 'mdss|mmcx|disp|sde' /sys/kernel/debug/pm_genpd/pm_genpd_summary
    grep -iE 'disp_cc|gcc_disp|phy_pll' /sys/kernel/debug/clk/clk_summary | cut -c1-110
    grep -iE 'vreg_l(11b|13b|2g|1i|3i)|panel' /sys/kernel/debug/regulator/regulator_summary
    for f in /sys/kernel/debug/device_component/*; do [ -f $f ] && { echo "$f"; cat $f; }; done
    grep -iE 'msm|mdss|dsi|sde' /proc/interrupts
}
console_off() { echo 0 >$1/bind; [ "$(cat $1/bind)" = 0 ]; }
bound_card() { # 从驱动已经绑定的设备出发，排除别的 GPU 或 DRM 卡
    local path card
    for path in "$1"/drm/card*; do
        card=${path##*/}
        case "$card" in card[0-9]*) ;; *) continue;; esac
        case "$card" in *-*) continue;; esac
        [ -e "$path" ] && [ -e "/dev/dri/$card" ] && { echo "$card"; return 0; }
    done
    return 1
}
release_display() { # 让自带驱动关屏并交出硬件
    local d=ae00000.display-subsystem p=/sys/bus/platform/drivers/msm-mdss card v u i
    [ -e "$p/$d" ] || { mark "$d is not bound to msm-mdss"; return 1; }
    card=$(bound_card "$p/$d/ae01000.display-controller") || { mark "the upstream display driver did not start, not touching it"; return 1; }
    mark "upstream display device: $card"
    for v in /sys/class/vtconsole/vtcon*; do
        grep -q 'frame buffer' "$v/name" || continue
        mark "unbinding the text console"
        limited 10 console_off "$v"
        case $? in
            0) ;;
            124) hang "the text console"; return 1;;
            *) mark "the text console is still bound"; return 1;;
        esac
    done
    mark "unbinding the upstream display driver"; echo "$d" >"$p/unbind" & u=$!; i=0
    while kill -0 $u 2>/dev/null && [ $i -lt 20 ]; do sleep 1; i=$((i+1)); done
    kill -0 $u 2>/dev/null && { hang "unbinding"; return 1; }
    wait "$u" || { mark "unbind failed"; return 1; }
    [ -e "$p/$d" ] && { mark "still bound"; return 1; }
    i=0
    while [ -e "/dev/dri/$card" ] && [ $i -lt 5 ]; do sleep 1; i=$((i+1)); done
    [ -e "/dev/dri/$card" ] && { mark "$card is still present"; return 1; }
    mark "upstream display driver released the hardware"
}
display_prepare() {
    state before; [ -z "$hung" ] && release_display || return 1
    sleep 1; state released; [ -z "$hung" ] || return 1
    mark "loading msm_drm.ko"; insmod $H/msm_drm.ko >>$G 2>&1 & m=$!; i=0
    while kill -0 $m 2>/dev/null && [ $i -lt 40 ]; do sleep 1; i=$((i+1)); done
    kill -0 $m 2>/dev/null && { hang insmod; return 1; }
    wait $m; r=$?; mark "insmod returned $r"; [ $r = 0 ] || return 1
    local mdp=/sys/bus/platform/drivers/msm_drm/ae00000.qcom,mdss_mdp
    i=0; while ! bound_card "$mdp" >/dev/null && [ $i -lt 20 ]; do sleep 1; i=$((i+1)); done
    state "vendor driver loaded"; [ -z "$hung" ] || return 1
    bound_card "$mdp" >/dev/null || { mark "no vendor display device appeared"; cat /sys/kernel/debug/devices_deferred >>$G; return 1; }
}
display_rd_ok() {
    # Only the current invocation. A rate-limited timeout is also visible in
    # subsequent cumulative samples. Never infer success from missing dmesg.
    awk -v target="$1" '
        function diff(x, y) { return x >= y ? x - y : x - y + 4294967296 }
        BEGIN {
            split("enc n base wr end us waits max_us timeouts", names)
            want=1
        }
        /HOUJI-SDE: starting kmstest RD_PTR v1$/ { start++ }
        start && /HOUJI-FLIP: vblank get failed/ { bad++ }
        start && /HOUJI-RD:/ {
            sub(/^.*HOUJI-RD: /, "")
            if (NF!=9) { bad++; next }
            for (i=1; i<=9; i++) {
                if (split($i,p,"=")!=2 || p[1]!=names[i] || p[2]!~/^[0-9]+$/ ||
                    length(p[2])>10 || p[2]+0>4294967295) bad++
                a[i]=p[2]+0
            }
            # n=240 closes the first pass. The second continues through 480.
            n=a[2]; base=a[3]; wr=a[4]; finish=a[5]; us=a[6]
            span=n-prev; extra=a[7]-waits
            if (n!=want || a[9] || extra<0 || extra>span ||
                a[8]<max_us || a[8]<us || (!a[7] && a[8]) ||
                (wr==base ? !extra : (extra==span || us || finish!=wr)) ||
                finish==base || diff(finish,base)>=2147483648) bad++
            if (prev && (enc!=a[1] || diff(base,last)<span-1 ||
                diff(finish,last)<=diff(base,last) || diff(finish,last)>=2147483648)) bad++
            enc=a[1]; prev=n; last=finish; waits=a[7]; max_us=a[8]
            want=(n<4 ? n+1 : (n==4 ? 60 : n+60))
        }
        END { exit (start!=1 || bad || (target!=240 && target!=480) || prev!=target) }
    '
}
display_wait_kms() {
    local k="$1" i=0
    while kill -0 "$k" 2>/dev/null && [ "$i" -lt 60 ]; do
        if grep -Eq '^KMS-TEST: (PASSED:|HOLD after cadence FAILED$)' /tmp/kms.txt; then
            # The holder never exits normally. Check once more before success.
            if grep -q 'FAILED' /tmp/kms.txt || ! kill -0 "$k" 2>/dev/null; then return 1; fi
            if ! dmesg | display_rd_ok 240; then
                mark "RD_PTR evidence missing or timeout FAILED"; return 1
            fi
            return 0
        fi
        sleep 1; i=$((i+1))
    done
    if kill -0 "$k" 2>/dev/null; then kill -9 "$k" 2>/dev/null; hang kmstest; fi
    return 1
}
display_test() {
    display_prepare || return 1
    local ok=0
    mark "starting kmstest RD_PTR v1"
    "$H/kmstest" --hold-on-cadence-failure >/tmp/kms.txt 2>&1 &
    display_wait_kms "$!" || ok=$?
    cat /tmp/kms.txt >>$G
    state "after the test"; [ -z "$hung" ] && return $ok; return 1
}
before_display() { :; }
gpu_key() {
    case $gpu in
    review) gpu=ready;; # 只解锁，再次出盘。保留 pstore 原件。
    ready)
        before_display
        printf '\033[2J\033[H\n\n %s\n\n Check colours from left to right:\n White yellow cyan green magenta red blue grey.\n %s\n Copy all files when HOUJI73 reappears.\n Restore the phone after the test.\n' "$test_title" "$test_help"; sleep 6
        mode=; echo "" >$g/UDC 2>/dev/null
        echo "7 4 1 7" >/proc/sys/kernel/printk; mark "display test START $(uname -r)"
        if display_test; then result="$test_pass"; else result="display test FAILED"; fi; mark "$result"; gpu=done
        make_disk() { display_disk; } # 重绑和定时更新也要限时
        publish_disk;;
    esac
}
display_disk() {
    if [ -z "$hung" ]; then
        limited 60 full_disk
        case $? in 0) return 0;; 124) hang "the full report";; esac
    fi
    mark "only the text logs are saved"
    limited 40 small_disk
}
small_disk() { # 不读任何驱动状态；用新的文件名和挂载点，避开可能卡住的旧任务
    { cat "$G"; echo "=== dmesg"; dmesg; } | redact >/tmp/small.log && write_disk /tmp/small /tmp/m small
}
last_steps() { l=$(cat /sys/fs/pstore/console-* 2>/dev/null | grep -E 'HOUJI-SDE|KMS-TEST' | tail -n 4); [ -n "$l" ] || l=$(cat /sys/fs/pstore/pmsg-* 2>/dev/null | grep HOUJI-SDE | tail -n 4); echo "$l" | sed -E 's/\[ *T?[0-9]+\]//; s/^/ /' | cut -c1-72; }
gpu_help() {
    echo " last result: ${result:-none}"
    case $gpu in
    review) echo " Logs of the previous display test were found. It ended at:"; last_steps; echo " 1. Copy ALL files from the HOUJI73 drive to the PC first"; echo " 2. Restore the phone. Do not press Volume Up to unlock.";;
    ready) echo " Copy all files first. Volume Up once: start the display test";;
    done) echo " Finished. Copy all files to the PC, then restore the phone";;
    esac
}
