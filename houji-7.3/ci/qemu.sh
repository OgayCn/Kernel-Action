#!/usr/bin/env bash
# 在 QEMU virt 上启动同一个 Image；只证明通用内核可启动，不能代替真机。
set -uo pipefail
img=$1; rd=$2; cpu=$3; log=$4
timeout 240 qemu-system-aarch64 -M virt,gic-version=3 -cpu "$cpu" -smp 4 -m 3G -nographic -no-reboot \
  -kernel "$img" -initrd "$rd" -append 'console=ttyAMA0 rdinit=/init panic=-1' > "$log" 2>&1 </dev/null
tail -60 "$log"
for want in READY 'modules ok' 'report disk ok' 'redact ok' 'tty1 ok' 'driver ufshcd-qcom ok' 'driver msm_dsi ok' 'driver sm8650-tlmm ok' 'key check ok'; do
  grep -q "HOUJI-INIT: $want" "$log" || { echo "::error::$cpu 缺少检查项: $want"; exit 1; }
done
if grep -nE 'Kernel panic|Oops|BUG:|WARNING: |CFI failure|Unable to handle|Unknown symbol |disagrees about version of symbol |version magic .* should be ' "$log"; then echo "::error::$cpu 启动日志中有内核错误"; exit 1; fi
