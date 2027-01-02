#!/usr/bin/env bash
# 取固定版本的 GKI 源码，套用移植补丁和设备树。用法：source.sh <目标目录>
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); dst=$1; source "$here/PINS.env"
git init -q "$dst"; cd "$dst"
git fetch -q --depth=1 --no-tags https://android.googlesource.com/kernel/common "$KERNEL_COMMIT"
git checkout -q FETCH_HEAD
while read -r p; do git apply --whitespace=nowarn "$here/patches/$p" || { echo "::error::补丁失败 $p"; exit 1; }; done < "$here/patches/series"
cp "$here/dsp/houji_dsp_boot.h" drivers/remoteproc/
# Keep the baseline independent of the board patch series.
git diff --exit-code "$KERNEL_COMMIT" -- arch/arm64/configs/gki_defconfig
python3 -B "$here/ci/test-config.py"
python3 -B "$here/ci/test-module-set.py"
python3 -B "$here/ci/test-touch-bus.py" .
python3 -B "$here/ci/test-touch-lifetime.py" .
python3 -B "$here/ci/test-touch-report.py" .
python3 -B "$here/ci/test-touch-snapshots.py" .
python3 -B "$here/ci/test-fastrpc.py" .
git diff --check -- drivers/pinctrl/qcom/pinctrl-lpass-lpi.{c,h} drivers/pinctrl/qcom/pinctrl-sm8650-lpass-lpi.c \
    sound/soc/qcom/qdsp6/{q6apm,q6prm}.c
for test in lpass-votes apm-ready prm-reply; do
    HOSTCC='gcc -fsanitize=undefined -fno-sanitize-recover=all' \
        python3 -B "$here/vendor-integration/test-$test.py" .
done
cp "$here"/dts/* arch/arm64/boot/dts/qcom/
echo 'dtb-$(CONFIG_ARCH_QCOM) += sm8650-xiaomi-houji.dtb sm8650-xiaomi-houji-kgsl.dtb' >> arch/arm64/boot/dts/qcom/Makefile
echo "已套用 $(wc -l < "$here/patches/series") 个补丁"
