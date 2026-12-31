/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _SDE_COMPAT_QCOM_SCM_H
#define _SDE_COMPAT_QCOM_SCM_H
#include <linux/errno.h>
#include <linux/firmware/qcom/qcom_scm.h>
/* Protected display is not supported. */
static inline int qcom_scm_mem_protect_sd_ctrl(u32 devid, phys_addr_t mem, u64 size, u32 vmid)
{
	return -EOPNOTSUPP;
}
#endif
