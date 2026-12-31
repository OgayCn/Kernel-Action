#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
[[ $# == 1 || $# == 2 ]] || exit 2
profile=${2-display}
flags=()
case "$profile" in
  display) ;;
  coexist) flags+=(-DHOUJI_KMS_ATOMIC -DHOUJI_KMS_PRIVATE) ;;
  *) echo "::error::unknown kmstest profile $profile"; exit 2 ;;
esac
here=$(cd "$(dirname "$0")" && pwd)
ndk="${ANDROID_NDK_ROOT:?}/toolchains/llvm/prebuilt/linux-x86_64/bin"
"$ndk/aarch64-linux-android34-clang" -O2 -Wall -Werror -static -s "${flags[@]}" "$here/kmstest.c" -o "$1"
elf=$("$ndk/llvm-readelf" -hl "$1")
grep -Eq 'Machine:[[:space:]]+AArch64' <<< "$elf"
if grep -q INTERP <<< "$elf"; then echo '::error::kmstest must be static'; exit 1; fi
