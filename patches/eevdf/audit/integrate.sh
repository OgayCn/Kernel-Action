#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Integration inputs of 50763240201. Only run on the owner's isolated CI runner.
set -euo pipefail
cd "$GITHUB_WORKSPACE"
test "$GITHUB_REPOSITORY" = OgayCn/Kernel-Action
test "$GITHUB_REF" = refs/heads/test/houji-kmi-audit
test "$GITHUB_EVENT_NAME" = workflow_dispatch
test "$CONFIG" = android14-6.1-LTS

# The private checkout is managed by the repository's existing authorization.
test "$(git -C kernel-patch rev-parse HEAD)" = "$KERNEL_PATCH_COMMIT"
git clone -b gki-android14-6.1 https://gitlab.com/simonpunk/susfs4ksu.git
git -C susfs4ksu checkout --detach "$SUSFS4KSU_COMMIT"
git clone https://github.com/ShirkNeko/SukiSU_patch.git
git -C SukiSU_patch checkout --detach "$SUKISU_PATCH_COMMIT"
test "$(git -C susfs4ksu rev-parse HEAD)" = "$SUSFS4KSU_COMMIT"
test "$(git -C SukiSU_patch rev-parse HEAD)" = "$SUKISU_PATCH_COMMIT"
(
    cd "$CONFIG"
    git clone https://github.com/Baka-SU/BakaSU.git KernelSU
    git -C KernelSU checkout --detach "$BAKASU_COMMIT"
    git -C KernelSU show "$BAKASU_COMMIT:kernel/setup.sh" > "$RUNNER_TEMP/ksu-input.sh"
    bash "$RUNNER_TEMP/ksu-input.sh" "$BAKASU_COMMIT"
    test "$(git -C KernelSU rev-parse HEAD)" = "$BAKASU_COMMIT"
)
# Same public preparation sequence as the device job. No KMI edits or packaging.
(
    cd "$CONFIG/common"
    # 应用 6.1 LTS / Mi-Patch 回退补丁
    for patch_file in \
      "../../kernel-patch/patches/drm_revert_valid_clones_check.patch" \
      "../../kernel-patch/patches/of_address_revert_3cell_support.patch" \
      "../../kernel-patch/patches/dwc3_revert_endpoint_allocation.patch"; do
      echo "Applying $(basename "$patch_file")..."
      git apply --check "$patch_file"
      git apply "$patch_file"
    done
    echo "6.1-lts patches complete..."
    # Unicode 零宽绕过修复与内存优化
    patch -p1 --forward < "../../kernel-patch/patches/optimized_mem_operations.patch"
    patch -p1 --forward < "../../kernel-patch/patches/file_struct_8bytes_align.patch"
    patch -p1 --forward < "../../kernel-patch/patches/reduce_cache_pressure.patch"
    cat "../../kernel-patch/patches/clear_page_16bytes_align.patch" | sed -e 's/SYM_FUNC_START_PI(clear_page)/SYM_FUNC_START_PI(__pi_clear_page)/' | patch -p1 -F3 --forward
    echo "Unicode patches complete..."
    patch -p1 --forward < "../../kernel-patch/patches/unicode_bypass_fix_6.1+.patch"
)
bash "$GITHUB_WORKSPACE/kernel-patch/susfs_fixes.sh"
(
    cd "$CONFIG"
    git clone https://github.com/vc-teahouse/Baseband-guard.git Baseband-guard
    git -C Baseband-guard checkout --detach "$BBG_COMMIT"
    bash Baseband-guard/setup.sh "$BBG_COMMIT"
    test "$(git -C Baseband-guard rev-parse HEAD)" = "$BBG_COMMIT"
    sed -i '/^config LSM$/,/^help$/{ /^[[:space:]]*default/ { /baseband_guard/! s/lockdown/lockdown,baseband_guard/ } }' common/security/Kconfig
    grep -q "baseband_guard" common/security/Kconfig
    TMP_REKERNEL="$RUNNER_TEMP/rekernel"
    test ! -e "$TMP_REKERNEL"
    git clone https://github.com/Sakion-Team/Re-Kernel.git "$TMP_REKERNEL"
    git -C "$TMP_REKERNEL" checkout "$REKERNEL_COMMIT"
    test "$(git -C "$TMP_REKERNEL" rev-parse HEAD)" = "$REKERNEL_COMMIT"
    test ! -e common/drivers/rekernel
    mkdir -p common/drivers/rekernel
    cp -a "$TMP_REKERNEL/LKM-Source/." common/drivers/rekernel/
    # 将上游外置模块配置适配为内核内置驱动
    REKERNEL_MAKEFILE="common/drivers/rekernel/Makefile"
    sed -i 's/^obj-m := rekernel\.o$/obj-$(CONFIG_REKERNEL) += rekernel.o/' "$REKERNEL_MAKEFILE"
    grep -qF 'ccflags-$(CONFIG_REKERNEL_LEGACY_NETLINK) += -DLEGACY_NETLINK' "$REKERNEL_MAKEFILE" || \
      echo 'ccflags-$(CONFIG_REKERNEL_LEGACY_NETLINK) += -DLEGACY_NETLINK' >> "$REKERNEL_MAKEFILE"
    sed -i '/^[[:space:]]*depends on MODULES[[:space:]]*$/d' common/drivers/rekernel/Kconfig
    # 挂载到驱动树
    if ! grep -qF 'source "drivers/rekernel/Kconfig"' common/drivers/Kconfig; then
      sed -i '/^endmenu$/i source "drivers/rekernel/Kconfig"' common/drivers/Kconfig
    fi
    if ! grep -qF 'obj-$(CONFIG_REKERNEL) += rekernel/' common/drivers/Makefile; then
      echo 'obj-$(CONFIG_REKERNEL) += rekernel/' >> common/drivers/Makefile
    fi
    # 修正头文件包含路径（适配 in-tree 编译）
    sed -i 's|#include <../android/binder_internal.h>|#include "../android/binder_internal.h"|g' common/drivers/rekernel/rekernel_binder.c
    # 补齐 5.10 binder_internal.h 使用 DEFINE_SHOW_ATTRIBUTE 所需的定义
    grep -qF '#include <linux/seq_file.h>' common/drivers/rekernel/rekernel_binder.c || \
      sed -i '/#include <linux\/kprobes.h>/a #include <linux/seq_file.h>' common/drivers/rekernel/rekernel_binder.c
)
