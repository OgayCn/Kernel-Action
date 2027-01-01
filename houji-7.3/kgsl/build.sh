#!/usr/bin/env bash
# 把高通公开的 KGSL 驱动编译成 7.3 的模块。用法：build.sh <已配置的内核源码树> <输出目录>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); k=$(realpath "$1"); out=$(realpath -m "$2"); source "$here/../PINS.env"; mkdir -p "$out"
s="$k/../kgsl"; rm -rf "$s"; git init -q "$s"
git -C "$s" fetch -q --depth=1 https://git.codelinaro.org/clo/la/platform/vendor/qcom/opensource/graphics-kernel.git "$KGSL_COMMIT"; git -C "$s" checkout -q FETCH_HEAD
while read -r p; do [ -z "$p" ] || git -C "$s" apply --whitespace=nowarn "$here/patches/$p" || { echo "::error::KGSL 补丁失败 $p"; exit 1; }; done < "$here/patches/series"
HOSTCC=clang python3 -B "$here/tests/test-open.py" "$s"
HOSTCC=clang python3 -B "$here/tests/test-pwrscale.py" "$s"
HOSTCC=clang python3 -B "$here/tests/test-thermal.py" "$s"
# 硬件围栏、CoreSight 依赖 7.3 没有的私有驱动；高通的调频器依赖安全区，调试阶段先固定在最低频率
sed -i '/HW_FENCE/d; /CORESIGHT/,/^endif/d; s/KGSL_POOL=1 \\$/KGSL_POOL=1/; s/msm-adreno-tz/powersave/' "$s/config/gki_pineapple.conf"; cat "$s/config/gki_pineapple.conf"
make -C "$k" ARCH=arm64 LLVM=1 CC="${CC:-clang}" -k -j"$(nproc)" M="$s" KERNEL_SRC="$k" CONFIG_ARCH_PINEAPPLE=y KBUILD_MODPOST_WARN="${MODPOST_WARN:-}" \
  KCFLAGS="-I$here/compat -I$k/drivers/iommu/arm/arm-smmu -include $here/compat/kgsl-compat.h -Wno-error" modules > "$out/kgsl-build.log" 2>&1 && ok=1 || ok=0
sed -E 's/^ +//' "$out/kgsl-build.log" | grep -oE '^[^ ]+\.[ch]:[0-9]+:[0-9]+: (fatal )?error: .*' | sed "s#^.*/kgsl/##" | sort -u > "$out/errors.txt" || true
echo "错误 $(wc -l < "$out/errors.txt") 处，涉及文件："; cut -d: -f1 "$out/errors.txt" | sort | uniq -c | sort -rn | head -40; head -200 "$out/errors.txt"; grep -E 'undefined!|modpost' "$out/kgsl-build.log" | sort -u | head -60 || true
[ $ok = 1 ] || { echo '::error::KGSL 编译未通过'; exit 1; }
cp "$s/msm_kgsl.ko" "$s/include/uapi/linux/msm_kgsl.h" "$out/"; ls -l "$out"
