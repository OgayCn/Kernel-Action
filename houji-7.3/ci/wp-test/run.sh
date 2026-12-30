#!/usr/bin/env bash
# 用法：run.sh <Image> <诊断 initramfs（只取其中的 busybox）>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); img=$(realpath "$1"); rd=$(realpath "$2"); w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
mkdir -p "$w/root/bin" "$w/x"; (cd "$w/x" && zcat "$rd" | cpio -id --quiet bin/busybox); cp "$w/x/bin/busybox" "$w/root/bin/"; ln -s busybox "$w/root/bin/sh"
aarch64-linux-gnu-gcc -static -O2 -Wall -Werror -o "$w/root/bin/wptest" "$here/wptest.c"; install -m755 "$here/init" "$w/root/init"
(cd "$w/root" && find . | cpio -o -H newc -R 0:0 --quiet | gzip > "$w/rd.gz")
head -c 67108864 /dev/urandom > "$w/disk"; before=$(sha256sum < "$w/disk")
timeout 180 qemu-system-aarch64 -M virt,gic-version=3 -cpu cortex-a76 -smp 2 -m 2G -nographic -no-reboot \
  -device ufs,id=ufs0,serial=citest -drive file="$w/disk",format=raw,if=none,id=d0 -device ufs-lu,drive=d0,bus=ufs0,lun=0 \
  -kernel "$img" -initrd "$w/rd.gz" -append 'console=ttyAMA0 rdinit=/init panic=-1' > wp-test.log 2>&1 </dev/null || true
grep -E 'WP-TEST|wptest|write protection rejected' wp-test.log || { tail -40 wp-test.log; exit 1; }
for want in 'disk is read-only' 'raw write rejected' 'read ok' 'done'; do grep -q "WP-TEST: $want" wp-test.log || { echo "::error::缺少: $want"; exit 1; }; done
[ "$(sha256sum < "$w/disk")" = "$before" ] || { echo '::error::写保护失效，测试磁盘被改变'; exit 1; }
echo '写保护有效：测试磁盘内容完全未变'
