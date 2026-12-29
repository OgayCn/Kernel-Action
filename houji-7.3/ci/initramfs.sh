#!/usr/bin/env bash
# 构建静态 arm64 busybox 和诊断 initramfs。用法：initramfs.sh <输出 cpio.gz>
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); out=$(realpath -m "$1"); source "$here/PINS.env"; w=$(mktemp -d); cd "$w"
curl -fsSL --retry 3 -o bb.tar.bz2 "https://busybox.net/downloads/busybox-$BUSYBOX_VERSION.tar.bz2" || \
  curl -fsSL --retry 3 -o bb.tar.bz2 "https://distfiles.gentoo.org/distfiles/busybox-$BUSYBOX_VERSION.tar.bz2"
echo "$BUSYBOX_SHA256  bb.tar.bz2" | sha256sum -c -
tar xf bb.tar.bz2; cd "busybox-$BUSYBOX_VERSION"
make -s ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- defconfig >/dev/null
sed -i 's/^# CONFIG_STATIC is not set/CONFIG_STATIC=y/; s/^CONFIG_TC=y/# CONFIG_TC is not set/' .config
(yes '' || true) | make -s ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- oldconfig >/dev/null
make -s -j"$(nproc)" ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- busybox
mkdir -p "$w/root/bin"; cp busybox "$w/root/bin/"; ln -s busybox "$w/root/bin/sh"; install -m755 "$here/initramfs/init" "$w/root/init"
cd "$w/root"; find . | LC_ALL=C sort | cpio -o -H newc -R 0:0 --quiet | gzip -9n > "$out"; ls -l "$out"
