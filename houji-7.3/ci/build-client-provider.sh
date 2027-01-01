#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Compile-only. Never load or publish. No edits to the ACK configuration or headers.
set -euo pipefail
export ARCH=arm64 LLVM=1
ci="$(cd "$(dirname "$0")" && pwd)"
cd "$RUNNER_TEMP"
T=$PWD
mkdir -p proxy/include/linux
cp soc/drivers/misc/qseecom_proxy.c proxy/
cp soc/include/linux/qseecom_kernel.h proxy/include/linux/
cat > proxy/Kbuild <<'EOF'
obj-m += qseecom_proxy.o
ccflags-y += -I$(src)/include -DCONFIG_QSEECOM_PROXY_MODULE=1
EOF
make -s -C k -j"$(nproc)" M="$T/proxy" modules
cp -r vendor/techpacks-conn/src/securemsm-kernel client
(cd client && git apply --whitespace=error "$ci/client-prototypes.patch")
h=client/soc
mkdir -p "$h"/{linux/{firmware/qcom,gunyah},soc/qcom,uapi/linux}
cp soc/include/linux/{qtee_shmbridge,mem-buf,qseecom_kernel}.h "$h/linux/"
cp soc/include/linux/firmware/qcom/qcom_scm.h "$h/linux/firmware/qcom/"
cp soc/include/linux/gunyah/{gh_rm_drv,gh_common}.h "$h/linux/gunyah/"
cp soc/include/soc/qcom/secure_buffer.h "$h/soc/qcom/"
cp soc/include/uapi/linux/{mem-buf,msm_ion,msm_ion_ids}.h "$h/uapi/linux/"
# Mirror the non-SI_CORE source selection. These module-local switches expose
# real prototypes so a disabled inline fallback cannot hide an unresolved API.
cat > client/Kbuild <<'EOF'
obj-m += smcinvoke_dlkm.o
smcinvoke_dlkm-y := smcinvoke/compat/smcinvoke_kernel.o smcinvoke/compat/smcinvoke.o
LINUXINCLUDE := -I$(src)/soc $(LINUXINCLUDE)
ccflags-y += -I$(src) -I$(src)/linux -I$(src)/include/linux -I$(src)/include/uapi -I$(src)/include/uapi/linux -I$(src)/soc/uapi
ccflags-y += -include $(src)/config/sec-kernel_defconfig.h
ccflags-y += -include $(src)/config/sec-kernel_defconfig_qseecom_compat.h
ccflags-y += -include $(src)/config/sec-kernel_defconfig_smcinvoke.h
ccflags-y += -DSMCINVOKE_TRACE_INCLUDE_PATH=$(src)/smcinvoke/compat
ccflags-y += -DCONFIG_QSEECOM_PROXY_MODULE=1 -DCONFIG_QTEE_SHM_BRIDGE=1
ccflags-y += -DCONFIG_QCOM_MEM_BUF_DEV_MODULE=1 -DCONFIG_QCOM_SECURE_BUFFER_MODULE=1
EOF
make -s -C k -j"$(nproc)" -k M="$T/client" smcinvoke_dlkm.o
llvm-nm -u client/smcinvoke_dlkm.o | awk '{print $NF}' | LC_ALL=C sort -u > client/imports
llvm-nm --defined-only client/smcinvoke_dlkm.o | awk '{print $NF}' | LC_ALL=C sort -u > client/definitions
cmp k/.config reference/kernel.config
cmp k/Module.symvers reference/Module.symvers
python3 -B "$ci/test-client-provider.py" "$T"
