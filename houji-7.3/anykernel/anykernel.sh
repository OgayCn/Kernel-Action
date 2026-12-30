### AnyKernel3 - Xiaomi 14 (houji) android18-7.3 bring-up
properties() { '
kernel.string=houji android18-7.3 bring-up (NOT for daily use)
do.devicecheck=1
do.modules=0
do.systemless=0
do.cleanup=1
do.cleanuponabort=1
device.name1=houji
'; } # end properties

block=boot
is_slot_device=1
ramdisk_compression=auto
patch_vbmeta_flag=auto
no_magisk_check=1
. tools/ak3-core.sh

# 四个分区必须成套替换：7.3 不能使用原厂 6.1 的设备树、overlay 和模块。
PARTS="boot init_boot vendor_boot dtbo"
# 原厂 vbmeta 对 boot 做链式校验，没有 AVB 尾部的 boot 会被 ABL 拒绝（解锁也一样）。
# 只把本机 vbmeta 的 flags（偏移 120，大端）改为 3，即关闭 hashtree 和校验。
ALL="$PARTS vbmeta"
SUFFIX=$(getprop ro.boot.slot_suffix)
BK=/sdcard/houji73-backup
case "$SUFFIX" in _a|_b) ;; *) abort "  -> Unknown slot: '$SUFFIX'" ;; esac
hash() { h=$(sha256sum "$1" 2>/dev/null) && [ ${#h} -gt 64 ] && echo "${h%% *}" || echo "unreadable:$1"; } # 读取失败时两边绝不相等
dev() { echo "/dev/block/by-name/$1$SUFFIX"; }

HYPER=; [ -f "$AKHOME/ramdisk-houji.lz4" ] && HYPER=1 # HyperOS 尝试包：init_boot 由本机备份现场组装
GPU=; [ -f "$AKHOME/fw.sha256" ] && GPU=1 # GPU 诊断包：固件取自本机，不随包分发
for p in $PARTS; do
    [ "$p$HYPER" = init_boot1 ] && continue
    [ -f "$AKHOME/$p.img" ] || abort "  -> Package is missing $p.img"
    [ -b "$(dev $p)" ] || abort "  -> Partition $p$SUFFIX not found"
    want=$(wc -c < "$AKHOME/$p.img"); have=$(blockdev --getsize64 "$(dev $p)")
    [ "$want" -le "$have" ] || abort "  -> $p.img is larger than the partition"
done
[ "$(head -c 4 "$(dev vbmeta)")" = "AVB0" ] || abort "  -> Unexpected vbmeta$SUFFIX contents"

# 第一次刷入：只备份并退出，不写任何分区。
if [ ! -f "$BK/COMPLETE$SUFFIX" ]; then
    mkdir -p "$BK" || abort "  -> Cannot create $BK"
    for p in $ALL; do
        ui_print "  -> Backing up $p$SUFFIX"
        dd if="$(dev $p)" of="$BK/$p$SUFFIX.img" bs=1M 2>/dev/null
        [ "$(hash "$BK/$p$SUFFIX.img")" = "$(hash "$(dev $p)")" ] || abort "  -> Backup of $p failed, nothing written"
    done
    (cd "$BK" && sha256sum *"$SUFFIX.img" > "SHA256SUMS$SUFFIX") && touch "$BK/COMPLETE$SUFFIX"; sync
    ui_print " " "  Backup saved: $BK" "  1. Copy that folder to a PC." \
        "  2. Create the file $BK/CONFIRM" "  3. Flash this zip again." \
        "  Android will NOT boot until the backup is restored."
    abort "  -> Backup only. No partition was changed."
fi
[ -f "$BK/CONFIRM" ] || abort "  -> Create $BK/CONFIRM after copying the backup to a PC."
(cd "$BK" && sha256sum -c "SHA256SUMS$SUFFIX" >/dev/null 2>&1) || abort "  -> Backup is damaged, nothing written"
for p in $ALL; do # 备份之后更新过系统、内核或 root，旧备份就不能再用
    [ "$(hash "$BK/$p$SUFFIX.img")" = "$(hash "$(dev $p)")" ] || abort "  -> $p changed since the backup. Rename $BK and start over. Nothing written"
done
if [ "$GPU" ]; then
    ib="$AKHOME/init_boot.img"; byte() { dd if="$ib" bs=1 skip=$1 count=1 2>/dev/null | od -An -tu1 | tr -d ' '; }
    rs=$(( $(byte 12) + $(byte 13) * 256 + $(byte 14) * 65536 + $(byte 15) * 16777216 ))
    zero() { [ $1 -eq 0 ] || head -c $1 /dev/zero; }
    entry() { # <包内路径> [文件]：输出一个 newc 条目
        sz=0; md=0; [ -n "$2" ] && { sz=$(wc -c < "$2"); md=33188; }; nl=$((${#1} + 1))
        printf '070701%08x%08x%08x%08x%08x%08x%08x%08x%08x%08x%08x%08x%08x%s\000' 0 $md 0 0 1 0 $sz 0 0 0 0 $nl 0 "$1"
        zero $(((4 - (110 + nl) % 4) % 4)); [ -z "$2" ] || { cat "$2"; zero $(((4 - sz % 4) % 4)); }
    }
    up() { echo $((($1 + 3) / 4 * 4)); }; full="  -> Cannot assemble init_boot (no space?), nothing written"
    { head -c $((4096 + rs)) "$ib" && zero $(((4 - rs % 4) % 4)); } > "$AKHOME/ib.new" || abort "$full"
    n=$(up $rs) # 预期长度单独计算，不从产物反推
    for f in $(cut -c67- "$AKHOME/fw.sha256"); do
        src=; for d in /vendor/firmware /odm/firmware /vendor/odm/firmware; do [ -s "$d/$f" ] && { src="$d/$f"; break; }; done
        [ "$src" ] || abort "  -> GPU firmware $f not found, nothing written"
        grep -q "^$(hash "$src")  $f\$" "$AKHOME/fw.sha256" || abort "  -> GPU firmware $f is another version, nothing written"
        ui_print "  -> Adding $src"; entry "houji/fw/$f" "$src" >> "$AKHOME/ib.new" || abort "$full"
        n=$((n + $(up $((110 + 10 + ${#f}))) + $(up $(wc -c < "$src"))))
    done
    entry 'TRAILER!!!' >> "$AKHOME/ib.new" || abort "$full"; n=$((n + 124))
    mv "$AKHOME/ib.new" "$ib" || abort "$full"
    printf "$(printf '\\%03o\\%03o\\%03o\\%03o' $((n & 255)) $((n >> 8 & 255)) $((n >> 16 & 255)) $((n >> 24 & 255)))" | dd of="$ib" bs=1 seek=12 conv=notrunc 2>/dev/null
    [ $(( $(byte 12) + $(byte 13) * 256 + $(byte 14) * 65536 + $(byte 15) * 16777216 )) = $n ] && [ "$(wc -c < "$ib")" = $((4096 + n)) ] && [ $((4096 + n)) -le "$(blockdev --getsize64 "$(dev init_boot)")" ] || abort "  -> Cannot assemble init_boot, nothing written"
fi
if [ "$HYPER" ]; then
    # 手机自带 ramdisk（含小米的 init）+ 测试用 ramdisk，两段都是 lz4 legacy，首尾相接
    st="$BK/init_boot$SUFFIX.img"; ib="$AKHOME/init_boot.img"
    byte() { dd if="$st" bs=1 skip=$1 count=1 2>/dev/null | od -An -tu1 | tr -d ' '; }
    rs=$(( $(byte 12) + $(byte 13) * 256 + $(byte 14) * 65536 + $(byte 15) * 16777216 ))
    magic=$(dd if="$st" bs=1 skip=4096 count=4 2>/dev/null | od -An -tx1 | tr -d ' ')
    [ "$(head -c 8 "$st")" = 'ANDROID!' ] && [ "$(byte 40)" = 4 ] && [ "$magic" = 02214c18 ] && [ $rs -gt 1500000 ] && [ $rs -lt 7000000 ] ||
        abort "  -> Backup init_boot is not a stock image, nothing written"
    dd if="$st" of="$ib" bs=4096 count=1 2>/dev/null
    { tail -c +4097 "$st" | head -c $rs; cat "$AKHOME/ramdisk-houji.lz4"; } >> "$ib"
    n=$(( rs + $(wc -c < "$AKHOME/ramdisk-houji.lz4") ))
    printf "$(printf '\\%03o\\%03o\\%03o\\%03o' $((n & 255)) $((n >> 8 & 255)) $((n >> 16 & 255)) $((n >> 24 & 255)))" | dd of="$ib" bs=1 seek=12 conv=notrunc 2>/dev/null
    [ "$(wc -c < "$ib")" = $((4096 + n)) ] && [ $((4096 + n)) -le "$(blockdev --getsize64 "$(dev init_boot)")" ] || abort "  -> Cannot assemble init_boot, nothing written"
fi
cp "$BK/vbmeta$SUFFIX.img" "$AKHOME/vbmeta.img" || abort "  -> Cannot prepare vbmeta, nothing written"
printf '\000\000\000\003' | dd of="$AKHOME/vbmeta.img" bs=1 seek=120 conv=notrunc 2>/dev/null
[ "$(wc -c < "$AKHOME/vbmeta.img")" = "$(wc -c < "$BK/vbmeta$SUFFIX.img")" ] && [ "$(dd if="$AKHOME/vbmeta.img" bs=1 skip=120 count=4 2>/dev/null | od -An -tx1 | tr -d ' ')" = 00000003 ] || abort "  -> Cannot prepare vbmeta, nothing written"
rm -f "$BK/CONFIRM"

restore() { # 逐个写回并读回核对
    bad=; for r in $ALL; do dd if="$BK/$r$SUFFIX.img" of="$(dev $r)" bs=1M 2>/dev/null || bad="$bad $r(write)"; done; sync
    for r in $ALL; do [ "$(hash "$BK/$r$SUFFIX.img")" = "$(hash "$(dev $r)")" ] || bad="$bad $r"; done
    [ -z "$bad" ] && ui_print "  -> backup restored and verified" || ui_print "  -> RESTORE FAILED for:$bad. Do NOT reboot into Android, restore them from fastboot"
}
for p in $ALL; do
    ui_print "  -> Writing $p$SUFFIX"
    blockdev --setrw "$(dev $p)" 2>/dev/null
    dd if="$AKHOME/$p.img" of="$(dev $p)" bs=1M 2>/dev/null; sync
    n=$(wc -c < "$AKHOME/$p.img")
    got=$(head -c "$n" "$(dev $p)" | sha256sum | cut -d' ' -f1)
    [ "$got" = "$(hash "$AKHOME/$p.img")" ] || { ui_print "  -> $p verify failed"; restore; abort "  -> Not installed"; }
done
ui_print " " "  Done. Restore from fastboot:" "  fastboot flash boot$SUFFIX boot$SUFFIX.img (and the other four)"
