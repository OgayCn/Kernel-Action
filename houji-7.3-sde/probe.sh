#!/usr/bin/env bash
# 把小米公开的高通显示驱动（SDE）移植补丁针对 7.3 编译，列出还差什么。移植完成前不产出可用的模块。
# 用法：probe.sh <内核源码树> <输出目录> [--joint-guest|--board-ci]。默认不额外安装模块。
set -euo pipefail
[[ $# -eq 2 || $# -eq 3 ]] || exit 2
readonly install_mode=${3:-none}
case "$install_mode" in
  none) ;;
  --joint-guest) test -d "$RUNNER_TEMP/joint-guest/lib/modules" ;;
  --board-ci) test -d "$RUNNER_TEMP/m/lib/modules"; test -d "$GITHUB_WORKSPACE/out" ;;
  *) echo "unknown SDE install mode" >&2; exit 2 ;;
esac
if [[ $install_mode != none ]]; then
  test -s "$1/Module.symvers"
fi
here=$(cd "$(dirname "$0")" && pwd); k=$(realpath "$1"); out=$(realpath -m "$2"); mkdir -p "$out"; compat="$here/../houji-7.3/kgsl/compat"
# 小米 14 与 14 Pro 共用的官方源码：vendor_opensource_display-drivers 的 shennong-u-oss
SDE_COMMIT=abe499b28a74c723bdf619e07add6923d8e3aec8
# 同一批公开源码中的内核（Xiaomi_Kernel_OpenSource 的 shennong-u-oss），只取高通私有接口的头文件；功能关闭时它们自带空实现
MI_KERNEL=317e609aa4fb956c3aff565b62215e5a8041ca0c
HEADERS="linux/ipc_logging.h linux/msm_dma_iommu_mapping.h linux/pinctrl/qcom-pinctrl.h linux/qti-smmu-proxy-callbacks.h linux/usb/dwc3-msm.h soc/qcom/secure_buffer.h
 linux/soc/qcom/altmode-glink.h linux/soc/qcom/msm_ext_display.h linux/soc/qcom/msm_hw_fence.h linux/soc/qcom/msm_mmrm.h linux/soc/qcom/panel_event_notifier.h linux/soc/qcom/qcom_sync_file.h linux/soc/qcom/spmi-pmic-arb.h"
w=$(mktemp -d); s="$w/sde"; stub="$w/stub"; mkdir -p "$stub"; git init -q "$s"
git -C "$s" fetch -q --depth=1 https://github.com/MiCode/vendor_opensource_display-drivers.git "$SDE_COMMIT"; git -C "$s" checkout -q FETCH_HEAD
for h in $HEADERS; do mkdir -p "$w/mi/$(dirname "$h")"; curl -fsSL --retry 5 --retry-all-errors -o "$w/mi/$h" "https://raw.githubusercontent.com/MiCode/Xiaomi_Kernel_OpenSource/$MI_KERNEL/include/$h"; done
while read -r p; do [ -z "$p" ] || git -C "$s" apply --whitespace=nowarn "$here/patches/$p" || { echo "::error::补丁失败 $p"; exit 1; }; done < "$here/patches/series"
# 先只看屏幕输出必需的部分。关掉：可信虚拟机、硬件围栏、HDCP、外接显示、转接芯片、时钟仲裁（MMRM）、显示专用电源协处理器（RSC，改由普通途径投票，与 7.3 自带驱动相同）、从外部文件加载面板参数
c="$s/config/gki_pineappledisp"
off='DRM_SDE_VM|QTI_HW_FENCE|QCOM_SPEC_SYNC|HDCP_QSEECOM|DRM_MSM_DP|DRM_MSM_DP_MST|QCOM_WCD939X_I2C|QCOM_FSA4480_I2C|MSM_MMRM|MSM_EXT_DISPLAY|MSM_SDE_ROTATOR|DRM_SDE_RSC|DSI_PARSER'
sed -i -E "/CONFIG_($off)(=| )/d" "$c.conf"; sed -i -E "/CONFIG_($off)( |\$)/d" "${c}conf.h"; # 内核自身配置里的同名开关会漏进来（DP、HDMI、旧芯片、电源总线的厂商私有接口），在这里关掉
for o in DRM_MSM_DP DRM_MSM_DP_MST DRM_MSM_HDMI DRM_MSM_MDP4 DRM_MSM_MDP5 SPMI_MSM_PMIC_ARB; do echo "#undef CONFIG_$o"; echo "#undef CONFIG_${o}_MODULE"; done >> "${c}conf.h"
cat "$c.conf" "${c}conf.h"
# 高通完整构建树里的符号表，这里没有
sed -i "/^KBUILD_EXTRA_SYMBOLS/d" "$s/msm/Kbuild"
# 设备树：能否编译，以及合并后的关键数值
q="$k/arch/arm64/boot/dts/qcom"; bash "$here/dts/fetch.sh" "$q/sde"
board=sm8650-xiaomi-houji
cp "$here/dts/$board"-{sde.dts,sde.dtsi,kgsl-sde.dts} "$q/"
# Replay N3 command lists through the patched C before spending time on the module.
HOSTCC=clang python3 "$here/tests/test-dsi-dma.py" "$s" "$k" --dts "$q/sde"
HOSTCC=clang python3 "$here/tests/test-workers.py" "$s"
HOSTCC=clang python3 "$here/tests/test-vbif.py" "$s"
HOSTCC=clang python3 "$here/tests/test-power.py" "$s"
HOSTCC=clang python3 "$here/tests/test-crtc.py" "$s"
HOSTCC=clang python3 "$here/tests/test-ddr-version.py" "$s"
HOSTCC=clang python3 "$here/tests/test-followers.py" "$s" "$k"
HOSTCC=clang python3 "$here/tests/test-frame-data.py" "$s"
HOSTCC=clang python3 "$here/tests/test-prime.py" "$s" "$k"
HOSTCC=clang python3 "$here/tests/test-prime-vmap.py" "$s" "$k"
HOSTCC=clang python3 "$here/tests/test-import-cpu.py" "$s" "$k"
HOSTCC=clang python3 "$here/tests/test-fences.py" "$s" "$k"
HOSTCC=clang python3 "$here/tests/test-input-status.py" "$s" "$k"
HOSTCC=clang python3 "$here/tests/test-scanout.py" "$s" "$k"
HOSTCC=clang python3 "$here/tests/test-flip.py" "$s" "$k"
HOSTCC=clang python3 "$here/tests/test-cmd-progress.py" "$s"
HOSTCC=clang python3 "$here/tests/test-timelines.py" "$s"
python3 -B "$here/native/test-progress.py"
HOSTCC=clang python3 "$here/tests/test-dumb.py" "$s"
# -L 只用于校验，指明 phandle 在属性内的准确位置。产物仍按 -@ 编译。
build_houji_dtbs() {
  local dt flags
  local -a targets=()
  for dt in "$@"; do
    grep -Fq "$dt" "$q/Makefile" || printf 'dtb-$(CONFIG_ARCH_QCOM) += %s\n' "$dt" >> "$q/Makefile"
    targets+=("qcom/$dt")
  done
  for flags in '-@ -L' '-@'; do
    make -C "$k" ARCH=arm64 LLVM=1 DTC_FLAGS="$flags" "${targets[@]}" >> "$out/dtb.log" 2>&1 || {
      tail -n 60 "$out/dtb.log"; echo '::error::设备树编译失败'; exit 1; }
    if [[ "$flags" == *-L ]]; then
      for dt in "$@"; do cp "$q/$dt" "$w/"; done
    fi
  done
}

: > "$out/dtb.log"
build_houji_dtbs "$board"-{kgsl,sde,kgsl-sde}.dtb
# 两份原厂树保留 Android 的源端 SPR 配置。各自派生同名 -rgb 树用于独立诊断。
for variant in sde kgsl-sde; do
  python3 -E "$here/dts/n3-rgb.py" generate "$q/$board-$variant.dtb" "$q/$board-$variant-rgb.dts" --variant "$variant"
done
build_houji_dtbs "$board"-{sde-rgb,kgsl-sde-rgb}.dtb
grep -E 'Warning|warning' "$out/dtb.log" | sort | uniq -c | sort -rn | sed -n '1,30p' || true
ci="$here/../houji-7.3/ci"
HOSTCC=clang python3 "$here/tests/test-n3-rgb.py" "$s" "$k"
for variant in sde kgsl-sde; do
  stock="$q/$board-$variant.dtb"
  rgb="$q/$board-$variant-rgb.dtb"
  python3 -E "$here/dts/n3-rgb.py" check "$stock" "$rgb" --variant "$variant"
  python3 -E "$here/tests/test-n3-commands.py" "$stock" "$rgb"
  HOSTCC=clang python3 "$here/tests/test-dsi-dma.py" "$s" "$k" --dtb "$rgb"
  HOSTCC=clang python3 "$here/tests/test-n3-modes.py" "$s" "$k" "$rgb"
  python3 -E "$here/dts/check-shared.py" "$stock" "$rgb"
  python3 -E "$ci/check-reserved.py" "$rgb" "$ci/reserved-OS4.0.2.0.XNCCN.txt"
done
for dt in kgsl kgsl-sde kgsl-sde-rgb; do
  python3 -E "$ci/rename-nodes.py" "$q/$board-$dt.dtb" "$w/$dt.dtb" soc@0=soc usb@a600000=dwc3@a600000
done
for suffix in '' '-rgb'; do
  combined="kgsl-sde$suffix.dtb"
  python3 -E "$here/../houji-7.3/kgsl/check-dt.py" "$q/$board-sde$suffix.dtb" "$q/$board-$combined"
  python3 -E "$here/dts/check-shared.py" "$q/$board-kgsl.dtb" "$q/$board-$combined"
  python3 -E "$here/dts/check-shared.py" "$w/kgsl.dtb" "$w/$combined"
  python3 -E "$ci/check-reserved.py" "$w/$combined" "$ci/reserved-OS4.0.2.0.XNCCN.txt"
done
python3 -E "$here/dts/check-combined.py" "$q" "$w"
python3 -E "$here/dts/check-combined.py" "$q" "$w" --rgb
python3 -E "$here/../houji-7.3/kgsl/tests/test-cooling.py" "$q/$board-kgsl-sde-rgb.dtb"
python3 -E "$ci/test-pmic.py" "$q/$board"-{kgsl,sde,sde-rgb,kgsl-sde,kgsl-sde-rgb}.dtb "$w"/{kgsl,kgsl-sde,kgsl-sde-rgb}.dtb
if [[ $install_mode == --board-ci ]]; then
  for feature in CPU_FREQ_THERMAL THERMAL_DEFAULT_GOV_STEP_WISE QCOM_TSENS; do
    grep -qx "CONFIG_${feature}=y" "$k/.config"
  done
  python3 -E "$ci/test-prime.py" "$k" "$q/$board-kgsl-sde-rgb.dtb"
fi
python3 -E "$here/tests/test-profile.py" "$q"
cp "$q/$board"-{kgsl-sde,kgsl-sde-rgb}.dtb "$out/"
cp "$q/$board-sde.dtb" "$out/$board-sde-stock.dtb"
case "$(cat "$here/diag/profile")" in
  display) variant=sde ;;
  coexist) variant=kgsl-sde ;;
  *) echo '::error::未识别的点屏测试类型'; exit 1 ;;
esac
cp "$q/$board-$variant-rgb.dtb" "$out/$board-sde.dtb"
echo "设备树编译通过，DISPLAY-DIAG 使用 $variant-rgb"
# 缺失的头文件以实际编译的报错为准：每轮把新发现的用空文件代替，再编译，直到没有新的
: > "$out/missing-headers.txt"; : > "$out/attempted.txt"; full=; [ -s "$k/Module.symvers" ] && full=1
for round in $(seq 1 30); do
  log="$out/build-$round.log"; r=0
  # 7.3 scripts/Makefile.modpost 默认用 M 搜索源码版本。msm/ 只是子目录，
  # setlocalversion 需要整个 Git 项目根目录才能获取真实的提交号。
  make -C "$k" ARCH=arm64 LLVM=1 CC="${CC:-clang}" -k -j"$(nproc)" M="$s/msm" module_srcpath="$s" KERNEL_SRC="$k" DISPLAY_ROOT="$s" CONFIG_ARCH_PINEAPPLE=y KBUILD_MODPOST_WARN="$([ "$full" ] || echo 1)" CONFIG_DRM_MSM_DP= CONFIG_DRM_MSM_DP_MST= \
    KCFLAGS="-I$here/compat -I$w/mi -I$compat -I$k/drivers/iommu/arm/arm-smmu -I$stub -include $here/compat/sde-compat.h -Wno-error -ferror-limit=0" modules > "$log" 2>&1 || r=$?
  sed -nE 's/^ +CC \[M\] +([^ ]+\.o)$/\1/p' "$log" | sort -u - "$out/attempted.txt" -o "$out/attempted.txt"
  new=$(sed -nE "s/.*fatal error: '([^']+)' file not found.*/\1/p" "$log" | sort -u)
  echo "第 $round 轮：make 返回 $r，新发现缺失头文件 $(printf '%s' "$new" | grep -c . || true) 个"
  [ -n "$new" ] || break
  while read -r h; do
    [ ! -e "$stub/$h" ] || { echo "::error::空文件没有生效：$h"; exit 1; }
    at=$(cd "$k" && find drivers include arch/arm64 -path "*/$(basename "$h")" | sed -n '1,3p' | tr '\n' ' '); n=$({ grep -rlE "#include *[<\"]$h[>\"]" "$s/msm" "$s/include" --include='*.[ch]' || true; } | wc -l)
    echo "$h | 引用它的文件 $n 个 | 7.3 中同名文件: ${at:-无}" >> "$out/missing-headers.txt"; mkdir -p "$stub/$(dirname "$h")"; : > "$stub/$h"
  done <<< "$new"
done
[ -z "$new" ] || { echo '::error::30 轮后仍有新的缺失头文件，清单不完整'; exit 1; }
cp "$log" "$out/final.log"
[ -s "$out/attempted.txt" ] || { tail -n 40 "$log"; echo '::error::没有编译任何文件，清单无效'; exit 1; }
echo "== 缺失头文件 $(wc -l < "$out/missing-headers.txt") 个"; cat "$out/missing-headers.txt"
grep -oE '[^ ]+\.[ch]:[0-9]+:[0-9]+: (fatal )?error: .*' "$log" | sed -E 's#^.*/sde/##' | sort -u > "$out/errors.txt" || true
: > "$out/ok.txt"; while read -r o; do f="$s/msm/$o"; [ -e "$f" ] || f="$k/$o"; [ -e "$f" ] || f="$o"; [ ! -e "$f" ] || echo "$o" >> "$out/ok.txt"; done < "$out/attempted.txt"
echo "== 实际编译 $(wc -l < "$out/attempted.txt") 个文件，成功 $(wc -l < "$out/ok.txt") 个"
echo "== 不重复的错误 $(wc -l < "$out/errors.txt") 处。缺失的头文件是用空文件代替的，会引发连带错误，所以这个数只能看分布，不代表实际工作量"
cut -d: -f1 "$out/errors.txt" | sort | uniq -c | sort -rn > "$out/errors-by-file.txt"; sed -n '1,60p' "$out/errors-by-file.txt"
sed -E 's/^[^:]+:[0-9]+:[0-9]+: (fatal )?error: //' "$out/errors.txt" | sort | uniq -c | sort -rn > "$out/errors-by-kind.txt"; sed -n '1,150p' "$out/errors-by-kind.txt"
echo '== 其他失败（链接、modpost、make）'; grep -E 'ERROR: modpost|undefined!|ld\.lld: error|No rule to make' "$log" | sort -u > "$out/link-errors.txt" || true; wc -l < "$out/link-errors.txt"; sed -n '1,60p' "$out/link-errors.txt"
# 内核树只做了 modules_prepare，没有完整的符号表，所以 modpost 的结论不可靠；列出驱动需要的全部外部符号，另行与完整构建核对
N=llvm-nm; find "$s" -name '*.o' ! -name '*.mod.o' ! -name 'msm_drm.o' > "$out/objects.txt"
xargs -r $N -u < "$out/objects.txt" 2>/dev/null | sed -nE 's/^ +U //p' | sort -u > "$w/need"; xargs -r $N --extern-only --defined-only < "$out/objects.txt" 2>/dev/null | awk 'NF==3{print $3}' | sort -u > "$w/have"
comm -23 "$w/need" "$w/have" > "$out/external-symbols.txt"; n=$(comm -23 <(sort -u "$out/attempted.txt") <(sort -u "$out/ok.txt") | wc -l)
echo "== 需要内核或其他模块提供的符号 $(wc -l < "$out/external-symbols.txt") 个（见 external-symbols.txt）$([ "$n" = 0 ] || echo "，有 $n 个文件没有编译出来，这份清单不完整")"
if [ "$full" ]; then
  [ "$r" = 0 ] && [ "$n" = 0 ] && [ ! -s "$out/link-errors.txt" ] && [ ! -s "$out/missing-headers.txt" ] || { echo "::error::显示驱动没有完整通过（make 返回 $r）"; exit 1; }
  cp "$s/msm/msm_drm.ko" "$out/"
  modinfo "$out/msm_drm.ko" | grep -E 'vermagic|scmversion|depends|import_ns'
  if grep -qx 'CONFIG_MODULE_SCMVERSION=y' "$k/.config"; then
    [[ "$(modinfo -F scmversion "$out/msm_drm.ko")" == "g${SDE_COMMIT:0:12}-dirty" ]] || {
      echo '::error::显示模块没有记录正确的小米源码版本'; exit 1; }
  fi
  echo '显示驱动编译并链接通过'
  # Optional private install for the joint QEMU test. Keep this separate
  # from both the normal board output and the original guest module tree.
  if [[ $install_mode == --joint-guest ]]; then
    test "$k" = "$RUNNER_TEMP/k" && test "$out" = "$RUNNER_TEMP/joint-sde" || exit 1
    test -d "$RUNNER_TEMP/joint-guest/lib/modules"
    make -s -C "$k" ARCH=arm64 LLVM=1 M="$s/msm" module_srcpath="$s" KERNEL_SRC="$k" DISPLAY_ROOT="$s" \
      CONFIG_ARCH_PINEAPPLE=y CONFIG_DRM_MSM_DP= CONFIG_DRM_MSM_DP_MST= \
      INSTALL_MOD_PATH="$RUNNER_TEMP/joint-guest" INSTALL_MOD_STRIP=1 modules_install
    cp "$s/msm/Module.symvers" "$out/Module.symvers"
    echo 'SDE installed in the joint guest only'
  # CI 单独编译同一份 Google 源码的虚拟显示模块。只供 QEMU 使用，
  # 不改手机配置、modules_install 结果或任何 AK3 的 ramdisk。
  elif [[ $install_mode == --board-ci ]]; then
    cp -r "$k/drivers/gpu/drm/vkms" "$w/vkms"
    make -s -C "$k" ARCH=arm64 LLVM=1 CC="${CC:-clang}" -j"$(nproc)" \
        M="$w/vkms" CONFIG_DRM_VKMS=m modules
    test "$(modinfo -F name "$w/vkms/vkms.ko")" = vkms
    test -z "$(modinfo -F depends "$w/vkms/vkms.ko")"
    bash "$here/../houji-7.3/ci/install-test-module.sh" "$k" "$w/vkms" vkms \
        "$GITHUB_WORKSPACE/out/ci-only/vkms.ko" CONFIG_DRM_VKMS=m
    # Replay against the same /soc tree installed in the combined image.
    # The standalone display image retains its original /soc@0 paths.
    install -m644 "$w/kgsl-sde-rgb.dtb" "$GITHUB_WORKSPACE/out/ci-only/native-rgb.dtb"
  fi
  exit 0
fi
echo "最后一轮 make 返回 $r。链接未核验：这里没有完整内核的符号表，要用 external-symbols.txt 与主构建的 Module.symvers 核对，上面的 modpost 输出不作数"
