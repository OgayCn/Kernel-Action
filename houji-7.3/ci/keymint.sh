#!/usr/bin/env bash
# 用运行环境自带的 NDK 编译临时软件密钥服务。用法：keymint.sh <输出文件> <msm_kgsl.h>
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); hdr=$(realpath -e "$2"); b="${ANDROID_NDK_ROOT:?}/toolchains/llvm/prebuilt/linux-x86_64/bin"
"$b/aarch64-linux-android34-clang++" -std=c++20 -O2 -Wall -Werror -fPIE -pie -static-libstdc++ -s "$here/hyperos/keymint.cpp" -o "$1" -lbinder_ndk
"$b/aarch64-linux-android34-clang" -O2 -Wall -Werror -static -s "$here/hyperos/mirror.c" -o "$(dirname "$1")/mirror"
# 接口定义随驱动一起从高通源码取出，见 kgsl/build.sh
"$b/aarch64-linux-android34-clang" -O2 -Wall -Werror -static -s -D__user= -I"$(dirname "$hdr")" "$here/kgsl/kgsltest.c" -o "$(dirname "$1")/kgsltest"
"$b/llvm-readelf" -hld "$1" | grep -E 'Machine|interpreter|NEEDED'
# Read all program headers. An early grep exit can break llvm-readelf's pipe under pipefail.
"$b/llvm-readelf" -l "$1" | grep '/system/bin/linker64' >/dev/null
# 除公开的系统库外不能依赖任何东西
if "$b/llvm-readelf" -d "$1" | grep NEEDED | grep -vE '\[(libbinder_ndk|libc|libm|libdl)\.so\]'; then echo '::error::依赖了意外的库'; exit 1; fi
