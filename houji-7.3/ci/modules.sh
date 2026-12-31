#!/usr/bin/env bash
# 把诊断环境需要的模块及其依赖追加到 initramfs。用法：modules.sh <modules.tar.zst> <initramfs.cpio.gz>
set -euo pipefail
tarball=$(realpath "$1"); rd=$(realpath "$2"); w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
want=(qcom_q6v5_pas qcom_battmgr pci-pwrctrl-pwrseq ath12k_wifi7)
mkdir "$w/all" "$w/root"; tar --zstd -xf "$tarball" -C "$w/all"; rel=$(ls "$w/all/lib/modules"); src="$w/all/lib/modules/$rel"; dst="$w/root/lib/modules/$rel"
for m in "${want[@]}"; do
  line=$(grep -E "(^|/)${m//-/[-_]}\.ko:" "$src/modules.dep") || { echo "::error::缺少模块 $m"; exit 1; }
  for f in ${line/:/ }; do install -Dm644 "$src/$f" "$dst/$f"; done
done
cp "$src"/modules.{order,builtin,builtin.modinfo} "$dst/"; depmod -b "$w/root" "$rel"
python3 -B "$(dirname "$0")/check-modules.py" "$(dirname "$tarball")" "$src" "$dst" "${want[@]}"
(cd "$w/root" && find . | LC_ALL=C sort | cpio -o -H newc -R 0:0 --quiet | gzip -9n) >> "$rd"
echo "已加入 $(find "$dst" -name '*.ko' | wc -l) 个模块"; size=$(stat -c %s "$rd"); echo "initramfs $size 字节"
[ "$size" -lt 8000000 ] || { echo '::error::initramfs 超过 init_boot 分区容量'; exit 1; }
