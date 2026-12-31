#!/usr/bin/env bash
# 组装点屏诊断包：不启动 HyperOS，存储只读，按键后切换到高通显示驱动。
# 用法：pack.sh <in: 内核、诊断 initramfs、msm_drm.ko、设备树和 pack-images.py 的输出> <mkbootimg.py> <输出目录>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); in=$(realpath "$1"); mk=$(realpath "$2"); out=$(realpath -m "$3"); source "$here/../../houji-7.3/PINS.env"; mkdir -p "$out"; w=$(mktemp -d); mkdir -p "$w/r/houji"
base="$here/../../houji-7.3"
profile=$(cat "$here/profile")
python3 -B "$here/check-profile.py" "$profile" "$in/sm8650-xiaomi-houji.dtb" "$in/vendor_boot.img"
cc="${ANDROID_NDK_ROOT:?}/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android34-clang"
bash "$here/build-kmstest.sh" "$w/r/houji/kmstest" "$profile"
install -m644 "$in/msm_drm.ko" "$w/r/houji/"
[[ ! -e "$out/fw.sha256" ]] || { echo '::error::输出目录已含 GPU 固件清单'; exit 1; }
case "$profile" in
  display)
    install -m644 "$here/display.sh" "$w/r/houji/gpu.sh" ;;
  coexist)
    mkdir "$w/r/houji/fw"
    install -m644 "$here/../native/sde-handoff.sh" "$w/r/houji/"
    "$cc" -O2 -Wall -Werror -static -s "$here/touch-signal.c" -o "$w/r/houji/tcmtest"
    "$cc" -O2 -Wall -Werror -static -s -D__user= -I"$in" "$base/kgsl/kgsltest.c" -o "$w/r/houji/kgsltest"
    install -m644 "$here/display.sh" "$here/touch.sh" "$in/msm_kgsl.ko" "$base/gpudiag/fw.sha256" "$w/r/houji/"
    install -m644 "$here/coexist.sh" "$w/r/houji/gpu.sh"
    printf '\n' >> "$w/r/houji/gpu.sh"
    cat "$here/private.sh" >> "$w/r/houji/gpu.sh"
    install -m644 "$here/../native/sample-progress.sh" "$w/r/houji/"
    install -m644 "$base/gpudiag/fw.sha256" "$out/" ;;
  *) exit 1 ;;
esac
echo "DISPLAY-DIAG profile $profile"
(cd "$w/r" && find . | LC_ALL=C sort | cpio -o -H newc -R 0:0 --quiet | gzip -9n) > "$w/seg"; cat "$in/initramfs.cpio.gz" "$w/seg" > "$out/display.rd"
python3 - "$in/init_boot.img" "$out/display.rd" "$out/init_boot.img" <<'PY'
import struct, sys
h = bytearray(open(sys.argv[1], 'rb').read(4096)); r = open(sys.argv[2], 'rb').read()
assert h[:8] == b'ANDROID!' and struct.unpack_from('<I', h, 8)[0] == 0 and struct.unpack_from('<I', h, 40)[0] == 4
struct.pack_into('<I', h, 12, len(r)); d = bytes(h) + r; assert len(d) <= 8388608, len(d)
open(sys.argv[3], 'wb').write(d + b'\0' * (-len(d) % 4096)); print('ramdisk', len(r))
PY
c='rdinit=/init console=tty0 consoleblank=0 fbcon=font:TER16x32 loglevel=4 clk_ignore_unused pd_ignore_unused regulator_ignore_unused panic=10 reboot=w reboot=panic_warm printk.devkmsg=on msm.skip_gpu=1'
python3 "$mk" --header_version 4 --kernel "$in/Image" --cmdline "$c" --os_version 14.0.0 --os_patch_level "$BOOT_PATCH_LEVEL" --output "$out/boot.img"
cp "$here/../../houji-7.3/README.md" "$out/DISPLAY-DIAG.md"
ls -l "$out"
