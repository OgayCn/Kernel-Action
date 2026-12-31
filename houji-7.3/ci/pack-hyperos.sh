#!/usr/bin/env bash
# 组装 HyperOS 尝试包的镜像。用法：pack-hyperos.sh <in: Image/dtb/initramfs/modules> <mkbootimg.py> <dtbo.img> <输出目录>
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); in=$(realpath "$1"); mk=$(realpath "$2"); dtbo=$(realpath "$3"); out=$(realpath -m "$4"); source "$here/PINS.env"; mkdir -p "$out"; w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
# 原厂设备路径是 /soc/... 和 a600000.dwc3，HyperOS 按这些名字找存储和 USB
python3 "$here/ci/rename-nodes.py" "$in/sm8650-xiaomi-houji-kgsl.dtb" "$w/dtb" soc@0=soc usb@a600000=dwc3@a600000
[ "$(fdtget "$w/dtb" /soc/rsc@17a00000/regulators-0/bob1 regulator-min-microvolt)" = 3296000 ] || { echo '::error::bob1 电压参数损坏'; exit 1; }
[ "$(fdtget "$w/dtb" /reboot-mode mode-recovery)" = 2 ] || { echo '::error::重启进 recovery 未改为 fastboot'; exit 1; }
for p in /soc/qcom,kgsl-3d0@3d00000 /soc/qcom,gmu@3d68000 /soc/ufshc@1d84000 /soc/dwc3@a600000 "$(fdtget "$w/dtb" /__symbols__ arch_timer)"; do fdtget -p "$w/dtb" "$p" >/dev/null || { echo "::error::设备树缺少 $p"; exit 1; }; done
python3 "$here/ci/check-reserved.py" "$w/dtb" "$here/ci/reserved-OS4.0.2.0.XNCCN.txt"
# 诊断环境 + 启动器；诊断脚本改名，避免覆盖手机自带的 /init
mkdir "$w/r"; python3 - "$in/initramfs.cpio.gz" "$w/part" <<'PY'
import sys, zlib
d = open(sys.argv[1], 'rb').read(); i = 0
while d:
    o = zlib.decompressobj(31); open(f'{sys.argv[2]}{i}', 'wb').write(o.decompress(d) + o.flush()); d = o.unused_data; i += 1
PY
for c in "$w"/part*; do (cd "$w/r" && cpio -idu --quiet < "$c"); done
mkdir -p "$w/r/houji" "$w/r/first_stage_ramdisk"; mv "$w/r/init" "$w/r/houji/diag"
install -m755 "$here/hyperos/start" "$here/hyperos/agent" "$w/r/houji/"; bash "$here/ci/mirror-test.sh"; bash "$here/ci/keymint.sh" "$w/r/houji/keymint" "$in/msm_kgsl.h"; install -m644 "$in/msm_kgsl.ko" "$w/r/houji/"; install -m644 "$here/hyperos/fstab.qcom" "$w/r/first_stage_ramdisk/"
[ ! -e "$w/r/init" ] && [ -x "$w/r/bin/busybox" ] && ls "$w/r/lib/modules"/*/modules.dep
(cd "$w/r" && find . | LC_ALL=C sort | cpio -o -H newc -R 0:0 --quiet) > "$w/r.cpio"; lz4 -l -12 -q -f "$w/r.cpio" "$out/ramdisk-houji.lz4"
printf '%s\n' androidboot.hardware=qcom androidboot.memcg=1 androidboot.usbcontroller=a600000.dwc3 > "$w/bootconfig"
c='rdinit=/houji/start console=tty0 consoleblank=0 fbcon=font:TER16x32 loglevel=4 clk_ignore_unused pd_ignore_unused regulator_ignore_unused panic=10 reboot=w reboot=panic_warm printk.devkmsg=on ufshcd_core.houji_overlay=1 houji_permissive=1 houji_hold_reboot=1 msm.skip_gpu=1'
python3 "$mk" --header_version 4 --kernel "$in/Image" --cmdline "$c" --os_version 14.0.0 --os_patch_level "$BOOT_PATCH_LEVEL" --output "$out/boot.img"
python3 "$mk" --header_version 4 --dtb "$w/dtb" --pagesize 4096 --base 0 --kernel_offset 32768 --ramdisk_offset 16777216 --dtb_offset 32505856 --tags_offset 256 \
  --vendor_cmdline bootconfig --vendor_bootconfig "$w/bootconfig" --vendor_boot "$out/vendor_boot.img"
cp "$w/dtb" "$out/sm8650-xiaomi-houji-kgsl-final.dtb"; cp "$dtbo" "$out/dtbo.img"; ls -l "$out"
