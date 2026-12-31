#!/usr/bin/env bash
# 组装独立 GPU 诊断包：不启动 HyperOS，存储只读，按键后只启动一次 GPU。
# 用法：pack-gpu.sh <in> <hy: pack-hyperos.sh 的输出> <mkbootimg.py> <输出目录>。固件不在包内，刷机时取自手机。
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); in=$(realpath "$1"); hy=$(realpath "$2"); mk=$(realpath "$3"); out=$(realpath -m "$4"); source "$here/PINS.env"; mkdir -p "$out"; w=$(mktemp -d)
mkdir -p "$w/nd" "$w/r/houji/fw"; bash "$here/ci/keymint.sh" "$w/nd/keymint" "$in/msm_kgsl.h" >/dev/null
install -m755 "$w/nd/kgsltest" "$w/r/houji/"; install -m644 "$in/msm_kgsl.ko" "$here"/gpudiag/{gpu.sh,fw.sha256} "$w/r/houji/"
(cd "$w/r" && find . | LC_ALL=C sort | cpio -o -H newc -R 0:0 --quiet | gzip -9n) > "$w/seg"; cat "$in/initramfs.cpio.gz" "$w/seg" > "$w/rd"
# 沿用已在真机上启动过的诊断包镜像头，只换 ramdisk
python3 - "$in/init_boot.img" "$w/rd" "$out/init_boot.img" <<'PY'
import struct, sys
h = bytearray(open(sys.argv[1], 'rb').read(4096)); r = open(sys.argv[2], 'rb').read()
assert h[:8] == b'ANDROID!' and struct.unpack_from('<I', h, 8)[0] == 0 and struct.unpack_from('<I', h, 40)[0] == 4
struct.pack_into('<I', h, 12, len(r)); d = bytes(h) + r; open(sys.argv[3], 'wb').write(d + b'\0' * (-len(d) % 4096)); print('ramdisk', len(r))
PY
# 不带 houji_overlay：写保护处于直接拒绝写入的模式
c='rdinit=/init console=tty0 consoleblank=0 fbcon=font:TER16x32 loglevel=4 clk_ignore_unused pd_ignore_unused regulator_ignore_unused panic=10 reboot=panic_warm printk.devkmsg=on msm.skip_gpu=1'
python3 "$mk" --header_version 4 --kernel "$in/Image" --cmdline "$c" --os_version 14.0.0 --os_patch_level "$BOOT_PATCH_LEVEL" --output "$out/boot.img"
cp "$hy"/{vendor_boot,dtbo}.img "$here/gpudiag/fw.sha256" "$out/"; ls -l "$out"
