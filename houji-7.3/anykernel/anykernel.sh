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
hash() { sha256sum "$1" | cut -d' ' -f1; }
dev() { echo "/dev/block/by-name/$1$SUFFIX"; }

for p in $PARTS; do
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
cp "$BK/vbmeta$SUFFIX.img" "$AKHOME/vbmeta.img" || abort "  -> Cannot prepare vbmeta, nothing written"
printf '\000\000\000\003' | dd of="$AKHOME/vbmeta.img" bs=1 seek=120 conv=notrunc 2>/dev/null
[ "$(wc -c < "$AKHOME/vbmeta.img")" = "$(wc -c < "$BK/vbmeta$SUFFIX.img")" ] || abort "  -> Cannot prepare vbmeta, nothing written"
rm -f "$BK/CONFIRM"

restore() { for r in $ALL; do dd if="$BK/$r$SUFFIX.img" of="$(dev $r)" bs=1M 2>/dev/null; done; sync; }
for p in $ALL; do
    ui_print "  -> Writing $p$SUFFIX"
    blockdev --setrw "$(dev $p)" 2>/dev/null
    dd if="$AKHOME/$p.img" of="$(dev $p)" bs=1M 2>/dev/null; sync
    n=$(wc -c < "$AKHOME/$p.img")
    got=$(head -c "$n" "$(dev $p)" | sha256sum | cut -d' ' -f1)
    [ "$got" = "$(hash "$AKHOME/$p.img")" ] || { restore; abort "  -> $p verify failed, backup restored"; }
done
ui_print " " "  Done. Restore from fastboot:" "  fastboot flash boot$SUFFIX boot$SUFFIX.img (and the other four)"
