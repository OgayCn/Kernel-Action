#!/usr/bin/env bash
# 离线试编译：小米公开的高通显示驱动（SDE）离 7.3 有多远。只产出清单，不产出可用的模块。
# 用法：probe.sh <已配置的内核源码树> <输出目录>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); k=$(realpath "$1"); out=$(realpath -m "$2"); mkdir -p "$out"; compat="$here/../houji-7.3/kgsl/compat"
# 小米 14 与 14 Pro 共用的官方源码：vendor_opensource_display-drivers 的 shennong-u-oss
SDE_COMMIT=abe499b28a74c723bdf619e07add6923d8e3aec8
w=$(mktemp -d); s="$w/sde"; stub="$w/stub"; mkdir -p "$stub"; git init -q "$s"
git -C "$s" fetch -q --depth=1 https://github.com/MiCode/vendor_opensource_display-drivers.git "$SDE_COMMIT"; git -C "$s" checkout -q FETCH_HEAD
# 先只看屏幕输出必需的部分。关掉：可信虚拟机、硬件围栏、HDCP、外接显示、转接芯片、时钟仲裁（MMRM）
c="$s/config/gki_pineappledisp"
off='DRM_SDE_VM|QTI_HW_FENCE|QCOM_SPEC_SYNC|HDCP_QSEECOM|DRM_MSM_DP|DRM_MSM_DP_MST|QCOM_WCD939X_I2C|QCOM_FSA4480_I2C|MSM_MMRM|MSM_EXT_DISPLAY|MSM_SDE_ROTATOR'
sed -i -E "/CONFIG_($off)(=| )/d" "$c.conf"; sed -i -E "/CONFIG_($off)( |\$)/d" "${c}conf.h"; cat "$c.conf" "${c}conf.h"
# 高通完整构建树里的符号表，这里没有
sed -i "/^KBUILD_EXTRA_SYMBOLS/d" "$s/msm/Kbuild"
# 缺失的头文件以实际编译的报错为准：每轮把新发现的用空文件代替，再编译，直到没有新的
: > "$out/missing-headers.txt"; : > "$out/attempted.txt"
for round in $(seq 1 30); do
  log="$out/build-$round.log"; r=0
  make -C "$k" ARCH=arm64 LLVM=1 CC="${CC:-clang}" -k -j"$(nproc)" M="$s/msm" KERNEL_SRC="$k" DISPLAY_ROOT="$s" CONFIG_ARCH_PINEAPPLE=y KBUILD_MODPOST_WARN=1 \
    KCFLAGS="-I$compat -I$k/drivers/iommu/arm/arm-smmu -I$stub -Wno-error -ferror-limit=0" modules > "$log" 2>&1 || r=$?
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
if [ "$r" = 0 ] && [ ! -s "$out/link-errors.txt" ]; then echo '全部编译并链接通过'; elif [ "$r" = 0 ]; then echo '全部编译通过，但有未解决的符号，不能使用'; else echo "最后一轮 make 返回 $r。没有全部编译通过时不会进行链接，所以缺失的符号还看不到"; fi
