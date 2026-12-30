/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _KGSL_COMPAT_SECURE_BUFFER_H
#define _KGSL_COMPAT_SECURE_BUFFER_H
#include <linux/errno.h>
#include <linux/scatterlist.h>
#define VMID_HLOS	0x3
#define VMID_CP_PIXEL	0xB
#define PERM_READ	0x4
#define PERM_WRITE	0x2
#define PERM_EXEC	0x1
/* Protected buffers need vendor-only memory assignment; refuse them. */
static inline int hyp_assign_table(struct sg_table *t, u32 *sv, int sn, int *dv, int *dp, int dn)
{
	return -EOPNOTSUPP;
}
#endif
