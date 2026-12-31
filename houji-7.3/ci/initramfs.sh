#!/usr/bin/env bash
# 构建静态 arm64 busybox 和诊断 initramfs。用法：initramfs.sh <输出 cpio.gz>
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); out=$(realpath -m "$1"); source "$here/PINS.env"; w=$(mktemp -d); cd "$w"
python3 -B "$here/ci/test-display-diag.py"
python3 -B "$here/../houji-7.3-sde/diag/test-analyze.py"
# 在内核编译同时回放两种点屏流程，并提前检查 NDK 的 UAPI 和链接。
tests="$here/../houji-7.3-sde/tests"
python3 -B "$tests/test-kmstest.py"
python3 -B "$tests/test-kmstest-coexist.py"
python3 -B "$tests/test-kmstest-dmabuf.py"
cc -std=gnu11 -O2 -Wall -Werror "$tests/kmstest-atomic.c" -o "$w/atomic-test"
"$w/atomic-test"
python3 -B "$tests/test-coexist.py"
python3 -B "$tests/test-touch-windows.py"
python3 -B "$tests/test-touch-signal.py"
if [[ -n "${ANDROID_NDK_ROOT:-}" ]]; then
  bash "$tests/../diag/build-kmstest.sh" "$w/kmstest"
  bash "$tests/../diag/build-kmstest.sh" "$w/kmstest-atomic" coexist
  "$ANDROID_NDK_ROOT/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android34-clang" \
    -O2 -Wall -Werror -static -s "$tests/../diag/touch-signal.c" -o "$w/tcmtest"
fi
curl -fsSL --retry 3 -o bb.tar.bz2 "https://busybox.net/downloads/busybox-$BUSYBOX_VERSION.tar.bz2" || \
  curl -fsSL --retry 3 -o bb.tar.bz2 "https://distfiles.gentoo.org/distfiles/busybox-$BUSYBOX_VERSION.tar.bz2"
echo "$BUSYBOX_SHA256  bb.tar.bz2" | sha256sum -c -
tar xf bb.tar.bz2; cd "busybox-$BUSYBOX_VERSION"
make -s ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- defconfig >/dev/null
# 精简版 modprobe 先尝试加载目标模块，失败后才解析依赖。使用 modules.sh
# 已生成的标准 modules.dep，在首次插入之前按顺序加载依赖。
sed -i 's/^CONFIG_MODPROBE_SMALL=y/# CONFIG_MODPROBE_SMALL is not set/' .config
# 1.37.0 的 x86 SHA 加速代码在 arm64 上无法编译，关闭即可（回退到通用 C 实现）
sed -i 's/^# CONFIG_STATIC is not set/CONFIG_STATIC=y/; s/^CONFIG_TC=y/# CONFIG_TC is not set/; s/^CONFIG_\(SHA1\|SHA256\)_HWACCEL=y/# CONFIG_\1_HWACCEL is not set/' .config
(yes '' || true) | make -s ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- oldconfig >/dev/null
grep -qx '# CONFIG_MODPROBE_SMALL is not set' .config
grep -qx 'CONFIG_MODPROBE=y' .config
grep -qx 'CONFIG_INSMOD=y' .config
grep -qx 'CONFIG_DEFAULT_DEPMOD_FILE="modules.dep"' .config
make -s -j"$(nproc)" ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- busybox
mkdir -p "$w/root/bin"; cp busybox "$w/root/bin/"; ln -s busybox "$w/root/bin/sh"; install -m755 "$here/initramfs/init" "$w/root/init"
install -Dm644 "$here/initramfs/export.sh" "$w/root/houji/export.sh"
cd "$w/root"; find . | LC_ALL=C sort | cpio -o -H newc -R 0:0 --quiet | gzip -9n > "$out"; ls -l "$out"
