#!/usr/bin/env bash
# 在 QEMU virt 上启动同一个 Image；只证明通用内核可启动，不能代替真机。
set -uo pipefail
img=$1; rd=$2; cpu=$3; log=$4
# 只给通用 QEMU 的临时副本附加 DMA 测试程序，避免带入任何真机包。
heap_test=0
dt=()
if [[ ${rd##*/} == initramfs.cpio.gz ]]; then
  here=$(cd "$(dirname "$0")" && pwd) || exit 1
  w=$(mktemp -d) || exit 1
  trap 'rm -rf "$w"' EXIT
  ndk="${ANDROID_NDK_ROOT:?}/toolchains/llvm/prebuilt/linux-x86_64/bin"
  "$ndk/aarch64-linux-android34-clang" -O2 -Wall -Werror -static -s "$here/qemu-dma-heap.c" -o "$w/qemu-dma-heap" || exit 1
  "$ndk/aarch64-linux-android34-clang" -O2 -Wall -Werror -static -s -DHOUJI_TEST_VKMS \
    "$here/../../houji-7.3-sde/diag/kmstest.c" -o "$w/qemu-kms" || exit 1
  "$ndk/aarch64-linux-android34-clang" -O2 -Wall -Werror -static -s -DHOUJI_TEST_VKMS -DHOUJI_KMS_ATOMIC \
    "$here/../../houji-7.3-sde/diag/kmstest.c" -o "$w/qemu-atomic" || exit 1
  cp "$(dirname "$img")/ci-only/vkms.ko" "$w/vkms.ko" || exit 1
  # Supply the runner distribution's regulatory database to virt only.
  test -s /lib/firmware/regulatory.db || exit 1
  install -Dm644 /lib/firmware/regulatory.db "$w/lib/firmware/regulatory.db" || exit 1
  cp "$rd" "$w/guest.gz" || exit 1
  (cd "$w" && printf '%s\n' qemu-dma-heap vkms.ko qemu-kms qemu-atomic lib/firmware lib/firmware/regulatory.db | cpio -o -H newc -R 0:0 --quiet | gzip -9n) >> "$w/guest.gz" || exit 1
  rd="$w/guest.gz"; heap_test=1
  qemu-system-aarch64 -M "virt,gic-version=3,dumpdtb=$w/virt.dtb" -cpu "$cpu" -smp 4 -m 3G -nographic -no-reboot -nic none || exit 1
  python3 -B "$here/display-pool.py" "$w/virt.dtb" "$w/pool.dtb" || exit 1
  dt=(-dtb "$w/pool.dtb")
fi
rc=0
timeout 240 qemu-system-aarch64 -M virt,gic-version=3 -cpu "$cpu" -smp 4 -m 3G -nographic -no-reboot -nic none \
  "${dt[@]}" -kernel "$img" -initrd "$rd" -append 'console=ttyAMA0 rdinit=/init panic=-1' > "$log" 2>&1 </dev/null || rc=$?
tail -60 "$log"
if (( rc )) || ! grep -Fq 'reboot: Power down' "$log"; then
  echo "::error::$cpu QEMU 未正常关机（退出码 $rc）"; exit 1
fi
for want in READY 'modules ok' 'report disk ok' 'redact ok' 'tty1 ok' 'driver ufshcd-qcom ok' 'driver msm_dsi ok' 'driver sm8650-tlmm ok' 'key check ok'; do
  grep -q "HOUJI-INIT: $want" "$log" || { echo "::error::$cpu 缺少检查项: $want"; exit 1; }
done
if (( heap_test )); then
  grep -Fq 'Loaded X.509 cert' "$log" || exit 1
  if grep -nE 'Problem (parsing|loading) in-kernel X[.]509|module verification failed|regulatory[.]db.*(fail|invalid|malformed)|failed to load regulatory[.]db' "$log"; then
    echo "::error::$cpu certificate, module or regulatory database failure"; exit 1
  fi
  for name in system system-movable display system-uncached; do
    grep -qE "^DMA-TEST: /dev/dma_heap/qcom,$name two 12816384-byte buffers ok[[:space:]]*$" "$log" ||
      { echo "::error::$cpu DMA heap qcom,$name"; exit 1; }
  done
  grep -q 'HOUJI-INIT: DMA buffers ok' "$log" || exit 1
  grep -q 'DMA-TEST: 164 MiB display CMA allocation and release verified' "$log" || exit 1
  if grep -Eq 'KMS-TEST: .*(FAILED|TIMEOUT)' "$log"; then echo "::error::$cpu VKMS"; exit 1; fi
  python3 -B "$here/check-vkms.py" "$log" || exit 1
fi
if grep -nE 'Kernel panic|Oops|BUG:|WARNING: |CFI failure|Unable to handle|Unknown symbol |disagrees about version of symbol |version magic .* should be ' "$log"; then echo "::error::$cpu 启动日志中有内核错误"; exit 1; fi
