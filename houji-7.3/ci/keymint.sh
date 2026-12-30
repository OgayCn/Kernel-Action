#!/usr/bin/env bash
# 用运行环境自带的 NDK 编译临时软件密钥服务。用法：keymint.sh <输出文件>
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); b="${ANDROID_NDK_ROOT:?}/toolchains/llvm/prebuilt/linux-x86_64/bin"
"$b/aarch64-linux-android34-clang++" -std=c++20 -O2 -Wall -Werror -fPIE -pie -static-libstdc++ -s "$here/hyperos/keymint.cpp" -o "$1" -lbinder_ndk
"$b/aarch64-linux-android34-clang" -O2 -Wall -Werror -static -s "$here/hyperos/mirror.c" -o "$(dirname "$1")/mirror"
# 接口定义取自高通驱动源码
curl -sfL "https://git.codelinaro.org/clo/la/platform/vendor/qcom/opensource/graphics-kernel/-/raw/$(. "$here/PINS.env"; echo "$KGSL_COMMIT")/include/uapi/linux/msm_kgsl.h" -o "$(dirname "$1")/msm_kgsl.h"
"$b/aarch64-linux-android34-clang" -O2 -Wall -Werror -static -s -D__user= -I"$(dirname "$1")" "$here/kgsl/kgsltest.c" -o "$(dirname "$1")/kgsltest"; rm "$(dirname "$1")/msm_kgsl.h"
"$b/llvm-readelf" -hld "$1" | grep -E 'Machine|interpreter|NEEDED'
"$b/llvm-readelf" -l "$1" | grep -q '/system/bin/linker64'
# 除公开的系统库外不能依赖任何东西
if "$b/llvm-readelf" -d "$1" | grep NEEDED | grep -vE '\[(libbinder_ndk|libc|libm|libdl)\.so\]'; then echo '::error::依赖了意外的库'; exit 1; fi
