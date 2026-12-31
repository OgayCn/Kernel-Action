# 由 init 载入。盘和缓存全在 tmpfs，U 盘只在写完并卸载后才绑定。
# 原始记录可能在解锁后被清掉，每次换盘都带上本次启动的脱敏副本。
redact() { sed -E 's/((serialno|serial|cell_id|cpuid|chipid|imei|meid)[^ =]* ?= ?)[^ ]+/\1REDACTED/g; s/([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}/xx:xx:xx:xx:xx:xx/g'; }
save_records() {
    local f saved
    mkdir -p /tmp/records || return 1
    for f in /sys/fs/pstore/*; do
        [ -f "$f" ] || continue
        saved="/tmp/records/${f##*/}.txt"
        [ -f "$saved" ] && continue
        redact <"$f" >"$saved.new" || return 1
        [ ! -s "$f" ] || [ -s "$saved.new" ] || return 1
        mv "$saved.new" "$saved" || return 1
    done
    return 0
}
copy_checked() { cp "$1" "$2" && cmp -s "$1" "$2"; }
write_state() {
    [ -n "$gpu" ] || return 0
    # 挂起后不再读取 DRM。小盘和完整盘的状态文件、pstore 路径相同。
    {
        echo "state: $gpu"
        if [ "$2" = small ]; then echo " limited report: no live display query"
        elif ls /sys/class/drm/card*-* >/dev/null 2>&1; then echo " screen: a display device exists"
        else echo " screen: NO display device, the screen stays black"; fi
        gpu_help
    } | redact >"$1.state" && [ -s "$1.state" ] && sed 's/$/\r/' "$1.state" >"$1.state.txt"
}
disk_files() {
    local f
    copy_checked "$1.txt" "$2/report.txt" && mkdir -p "$2/pstore" || return 1
    for f in /tmp/records/*.txt; do
        [ -f "$f" ] || continue
        copy_checked "$f" "$2/pstore/${f##*/}" || return 1
    done
    if [ -s /tmp/kgsl-snapshot.bin ]; then copy_checked /tmp/kgsl-snapshot.bin "$2/kgsl-snapshot.bin" || return 1; fi
    [ -z "$gpu" ] || copy_checked "$1.state.txt" "$2/state-$gpu.txt"
}
write_disk() { # 临时文件前缀、挂载点、模式
    local rc=0
    [ -s "$1.log" ] && sed 's/$/\r/' "$1.log" >"$1.txt" && [ -s "$1.txt" ] || return 1
    save_records && write_state "$1" "$3" || return 1
    # 每次都换 inode；不要让后台 USB 或者上一次超时任务碰到新盘
    rm -f "$1.img" && mkdir -p "$2" &&
        dd if=/dev/zero of="$1.img" bs=1M count=16 2>/dev/null && mkfs.vfat -n HOUJI73 "$1.img" >/dev/null &&
        mount -t vfat -o loop "$1.img" "$2" || return 1
    disk_files "$1" "$2" || rc=1
    umount "$2" && [ "$rc" = 0 ] && mv -f "$1.img" /tmp/disk.img
}
full_disk() {
    report | redact >/tmp/report.log && write_disk /tmp/report /mnt full
}
make_disk() { full_disk; }
publish_disk() {
    mode=
    make_disk && usb_start disk && mode=disk
}

watch_key() {
    local input
    [ -n "$mode" ] && [ "$gpu" != done ] || return
    [ -n "$reader" ] && kill -0 "$reader" 2>/dev/null && return
    [ -e /tmp/key ] && return
    for input in /sys/class/input/event*; do
        [ "$(cat "$input/device/name" 2>/dev/null)" = gpio-keys ] || continue
        [ -e "/dev/input/${input##*/}" ] || continue
        ( volume_up <"/dev/input/${input##*/}" && sleep 1 && : >/tmp/key ) &
        reader=$!
        return
    done
}
disk_tick() {
    # 启动、掉线期间不接受按键。首次成功绑定之后才打开 evdev。
    if [ -z "$mode" ]; then
        rm -f /tmp/key
        if [ "$n" -ge 40 ] && [ $((n % 5)) -eq 0 ]; then
            if publish_disk && [ "${seen:-0}" -ge 8 ]; then refreshed=1; fi
            screen
        fi
    elif [ -e /tmp/key ]; then
        rm -f /tmp/key
        if [ -n "$gpu" ]; then
            if [ "$gpu" = review ]; then gpu_key; publish_disk; else gpu_key; fi
        elif [ "$mode" = disk ]; then mode=; usb_start serial && mode=serial
        elif [ "$mode" = serial ]; then
            [ -n "$shpid" ] && kill "$shpid" 2>/dev/null; shpid=
            publish_disk
        fi
        screen
    elif [ "$mode" = disk ] && [ -z "$refreshed" ] && [ "$(cat /sys/class/udc/*/state 2>/dev/null)" = configured ]; then
        # 第一次被电脑识别 8 秒后更新报告；重绑失败留空 mode，五秒内重试。
        seen=$((${seen:-0}+1))
        if [ "$seen" -ge 8 ]; then publish_disk && refreshed=1; screen; fi
    fi
    if [ -z "$mode" ] && [ -n "$reader" ]; then
        kill "$reader" 2>/dev/null; reader=
    fi
    watch_key
}
