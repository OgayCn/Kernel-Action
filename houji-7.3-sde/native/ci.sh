#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Run from the repository root with extracted houji-kernel and houji-initramfs.
# Everything generated here stays inside RUNNER_TEMP.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
inputs=$(realpath "$1")
mode=$2
case "$mode" in replay|full|listed) ;; *) exit 2;; esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for tool in start volume test-volume; do
  aarch64-linux-gnu-gcc -static -std=gnu11 -O2 -Wall -Wextra -Werror -s \
      "$here/$tool.c" -o "$tmp/$tool"
done
mkdir "$tmp/modules"
tar --zstd -xf "$inputs/modules.tar.zst" -C "$tmp/modules"
base=(--kernel "$inputs/Image" --ramdisk "$inputs/initramfs.cpio.gz")
apps=(--starter "$tmp/start" --volume "$tmp/volume")
files=("${base[@]}" "${apps[@]}" --module-tree "$tmp/modules")
if [ "$mode" = listed ]; then
  python3 -B "$here/../../houji-7.3/vendor-integration/lpass-clocks.py" "$tmp/modules" \
    "$inputs/ci-only/native-rgb.dtb" "$inputs/sm8650-xiaomi-houji-sde.dtb"
  aarch64-linux-gnu-gcc -static -std=gnu11 -O2 -Wall -Wextra -Werror -s \
    "$here/test-binder.c" -o "$tmp/binder"
  python3 -B "$here/test-binder.py" "${base[@]}" --client "$tmp/binder"
  python3 -B "$here/aosp/build.py" "$tmp/listed"
  python3 -B "$here/test-listed.py" "${files[@]}" --test-volume "$tmp/test-volume" \
    --dtb "$inputs/ci-only/native-rgb.dtb" --client "$tmp/listed"
  python3 -B "$here/test-drivers.py" "${base[@]}" --module-tree "$tmp/modules" \
    --dtb "$inputs/ci-only/native-rgb.dtb" --client "$tmp/listed"
  extra=()
  if grep -qx 'CONFIG_RMNET=m' "$inputs/kernel.config"; then
    grep -qx 'CONFIG_QCOM_IPA=m' "$inputs/kernel.config"
    aarch64-linux-gnu-gcc -static -std=gnu11 -O2 -Wall -Wextra -Werror -s \
      "$here/test-rmnet.c" -o "$tmp/rmnet"
    extra=(--rmnet "$tmp/rmnet")
  fi
  python3 -B "$here/test-phases.py" "${base[@]}" --module-tree "$tmp/modules" \
    --dtb "$inputs/ci-only/native-rgb.dtb" --client "$tmp/listed" "${extra[@]}"
  exit 0
fi
python3 -B "$here/test-fragment.py" "${files[@]}"
python3 -B "$here/test-closure.py" "${files[@]}" --test-volume "$tmp/test-volume" --dtb "$inputs/ci-only/native-rgb.dtb"
python3 -B "$here/test-report.py" "${base[@]}"
python3 -B "$here/test-start.py" "${base[@]}" "${apps[@]}" --test-volume "$tmp/test-volume"
if [ "$mode" = full ]; then
  python3 -B "$here/test-haptics.py" "$inputs" "$tmp/modules"
  python3 -B "$here/fragment.py" "${files[@]}" --output "$tmp/native.cpio"
  (cd "$tmp" && cpio -it --quiet <native.cpio >entries && test "$(wc -l <entries)" -eq 25)
  echo 'PASS native fragment built and verified in a temporary directory'
else
  python3 -B "$here/test-first-stage.py" "${base[@]}" --module-tree "$tmp/modules"
  python3 -B "$here/test-storage.py" "${base[@]}"
fi
