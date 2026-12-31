#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Reuse exactly the client tests run before producing the diagnostic ramdisk.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
w=$(realpath "${1:?temporary build directory required}")
cd "$w"
python3 -B "$here/ci/test-display-diag.py"
python3 -B "$here/../houji-7.3-sde/diag/test-analyze.py"
# 在内核编译同时回放两种点屏流程，并提前检查 NDK 的 UAPI 和链接。
tests="$here/../houji-7.3-sde/tests"
python3 -B "$tests/test-kmstest.py"
python3 -B "$tests/test-kmstest-coexist.py"
python3 -B "$tests/test-kmstest-dmabuf.py"
cc -std=gnu11 -O2 -Wall -Werror "$tests/kmstest-atomic.c" -o "$w/atomic-test"
"$w/atomic-test"
python3 -B "$tests/test-private.py"
python3 -B "$tests/test-private-round.py"
python3 -B "$tests/test-coexist.py"
python3 -B "$tests/test-touch-windows.py"
python3 -B "$tests/test-touch-signal.py"
if [[ -n "${ANDROID_NDK_ROOT:-}" ]]; then
  bash "$tests/../diag/build-kmstest.sh" "$w/kmstest"
  bash "$tests/../diag/build-kmstest.sh" "$w/kmstest-atomic" coexist
  "$ANDROID_NDK_ROOT/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android34-clang" \
    -O2 -Wall -Werror -static -s "$tests/../diag/touch-signal.c" -o "$w/tcmtest"
fi
