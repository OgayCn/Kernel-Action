#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Build in temporary storage after the system archive has been captured.
set -euo pipefail
kernel=$(realpath "$1")
bundle=$(realpath "$2")
here=$(cd "$(dirname "$0")"/../touch-vendor && pwd)
pin=8b3804eeb81ff9fb5e3ffe1d811d5f5088ae8ff1
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
compare_inputs() {
    cmp "$kernel/.config" "$bundle/kernel.config"
    cmp "$kernel/Module.symvers" "$bundle/Module.symvers"
    cmp "$kernel/arch/arm64/boot/Image" "$bundle/Image"
}
compare_inputs
for case_name in core spi power; do
    gcc -std=gnu11 -O2 -Wall -Wextra -Werror -UNDEBUG "$here/test-$case_name.c" -o "$tmp/$case_name"
    "$tmp/$case_name"
done
git init -q "$tmp/vendor"
(
    cd "$tmp/vendor"
    git remote add origin https://github.com/ninthcj/SM8650-houji
    git config remote.origin.promisor true
    git config remote.origin.partialclonefilter blob:none
    git sparse-checkout set xiaomi-modules/src/touch
    git fetch -q --no-tags --depth=1 --filter=blob:none origin "$pin"
    git checkout -q --detach FETCH_HEAD
    test "$(git rev-parse HEAD)" = "$pin"
)
python3 -B "$here/probe.py" prepare "$kernel" "$tmp/vendor" "$tmp/probe"
python3 -B "$here/test-points.py" "$tmp/probe"
python3 -B "$here/probe.py" link "$kernel" "$tmp/vendor" "$tmp/probe"
llvm-nm --undefined-only "$bundle/msm_drm.ko" > "$tmp/panel"
llvm-nm --undefined-only "$tmp/probe/synaptics_tcm2.ko" > "$tmp/touch"
for func in prepare enable disable unprepare add remove; do
    grep -w "drm_panel_$func" "$tmp/panel"
done
for func in add_follower remove_follower; do
    grep -w "drm_panel_$func" "$tmp/touch"
done
compare_inputs
echo 'PASS SDE and touch link against the same DRM core. No phone binding or firmware operations.'
