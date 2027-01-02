#!/usr/bin/env bash
# 用法：run.sh <Image> <诊断 initramfs（只取其中的 busybox）>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); img=$(realpath "$1"); rd=$(realpath "$2"); w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
mkdir -p "$w/root/bin" "$w/x"; (cd "$w/x" && zcat "$rd" | cpio -id --quiet bin/busybox); cp "$w/x/bin/busybox" "$w/root/bin/"; ln -s busybox "$w/root/bin/sh"
aarch64-linux-gnu-gcc -static -O2 -Wall -Werror -o "$w/root/bin/wptest" "$here/wptest.c"; install -m755 "$here/init" "$w/root/init"
(cd "$w/root" && find . | cpio -o -H newc -R 0:0 --quiet | gzip > "$w/rd.gz")
head -c 67108864 /dev/urandom > "$w/disk"
# A binary sample starting with LF used to be mistaken for an empty line.
printf '\n' | dd of="$w/disk" bs=1 seek=33554432 conv=notrunc status=none
before=$(sha256sum < "$w/disk")
boot() { # 模式 内核参数 必须出现的检查项...
  local mode=$1 args=$2 log="wp-test-$1.log" status=0; shift 2; echo "== $mode"
  timeout 180 qemu-system-aarch64 -M virt,gic-version=3 -cpu cortex-a76 -smp 2 -m 2G -nographic -no-reboot \
    -device ufs,id=ufs0,serial=citest -drive file="$w/disk",format=raw,if=none,id=d0 -device ufs-lu,drive=d0,bus=ufs0,lun=0 \
    -kernel "$img" -initrd "$w/rd.gz" -append "console=ttyAMA0 rdinit=/init panic=-1 $args" > "$log" 2>&1 </dev/null || status=$?
  [ "$(sha256sum < "$w/disk")" = "$before" ] || { echo "::error::$mode 测试磁盘被改变"; exit 1; }
  [ "$status" = 0 ] || { tail -40 "$log"; exit "$status"; }
  grep -E 'WP-TEST|wptest|ufs: |overlay' "$log" || { tail -40 "$log"; exit 1; }
  for want in "$@" 'discard disabled before IO and after rescan' done; do grep -q "WP-TEST: $want" "$log" || { echo "::error::$mode 缺少: $want"; exit 1; }; done
  if grep -nE 'Kernel panic|Oops|BUG:|WARNING: |CFI failure|I/O error|critical target error|Issue discard.*failed' "$log"; then echo "::error::$mode 出现内核错误"; exit 1; fi
  echo "$mode: 测试磁盘内容完全未变"
}
boot reject '' 'disk is read-only' 'raw write rejected' 'read ok'
boot overlay 'ufshcd_core.houji_overlay=1' 'disk looks writable' 'range had data' 'blank range hidden' 'mixed read correct' \
  'write inside blank range' 'filesystem survives remount' 'discard refused'
