#!/usr/bin/env bash
# 用法：run.sh <Image> <ramdisk-houji.lz4>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); img=$(realpath "$1"); rd=$(realpath "$2"); w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
mkdir "$w/r"; install -m755 "$here/init" "$w/r/ci-init"; mkdir "$w/r/houji"
printf '#!/system/bin/sh\necho fake keymint\n: >/dev/houji-keymint.ready\nsleep 1000\n' > "$w/r/houji/keymint"
(cd "$w/r" && printf '%s\n' ci-init houji/keymint | cpio -o -H newc -R 0:0 --quiet) > "$w/c"; lz4 -l -q -f "$w/c" "$w/c.lz4"; cat "$rd" "$w/c.lz4" > "$w/rd"
timeout 150 qemu-system-aarch64 -M virt,gic-version=3 -cpu cortex-a76 -smp 4 -m 3G -nographic -no-reboot -kernel "$img" -initrd "$w/rd" \
  -append 'console=ttyAMA0 rdinit=/ci-init panic=-1 loglevel=7 printk.devkmsg=on ignore_loglevel houji_hold_reboot=1' > agent-test.log 2>&1 </dev/null || true
sed -n '/Run .ci-init/,$p' agent-test.log | cut -c1-200 | head -80; grep -E 'AGENT-TEST|HOUJI-AGENT' agent-test.log || { tail -40 agent-test.log; exit 1; }
for want in 'tracing [23][0-9] points' 'AGENT-TEST: GPU trace works' 'AGENT-TEST: GPU driver loads and unloads: yes' 'AGENT-TEST: graphics heaps present' 'AGENT-TEST: switched root, old ramdisk gone: 0' 'HOUJI-AGENT: fstab adjusted' 'AGENT-TEST: fstab adjusted in init namespace' 'AGENT-TEST: bind mount visible' 'NOT continuing, still reachable: /odm/bin/hw/android.hardware.weaver-service.nxp-qti[[:space:]]*$' 'AGENT-TEST: held back while weaver was unblocked' 'AGENT-TEST: strongbox undeclared when servicemanager reads' 'declarations hidden before servicemanager: 1' 'AGENT-TEST: every secure service blocked' 'AGENT-TEST: gatekeeper removed only' 'AGENT-TEST: properties set' 'HOUJI-AGENT: logs ready: [1-9][0-9]* files, 5[0-9] bytes of logcat' 'AGENT-TEST: software keymint started first' 'AGENT-TEST: switched namespace, commands unavailable' 'secure services still blocked in the new namespace' 'HOUJI: ignoring kill-all' 'HOUJI-ATTEMPT: init asked to reboot .* by busybox/1, holding' 'HOUJI-ATTEMPT: init asked to reboot .* by (busybox|reboot)/[0-9]{2,}, holding' 'AGENT-TEST: done'; do
  grep -qE "$want" agent-test.log || { echo "::error::采集程序缺少: $want"; exit 1; }; done
if grep -q 'SECRET123' agent-test.log; then echo '::error::日志未脱敏'; exit 1; fi
echo '采集程序在切换根目录后工作正常'
