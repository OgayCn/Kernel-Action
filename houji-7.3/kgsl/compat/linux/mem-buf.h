/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _KGSL_COMPAT_MEM_BUF_H
#define _KGSL_COMPAT_MEM_BUF_H
#include <linux/dma-buf.h>
#include <linux/slab.h>
#include <soc/qcom/secure_buffer.h>
/* 7.3 has no buffers owned by another VM: every dma-buf belongs to HLOS. */
static inline int mem_buf_dma_buf_copy_vmperm(struct dma_buf *b, int **vmids, int **perms, int *n)
{
	*vmids = kmalloc(sizeof(int), GFP_KERNEL);
	*perms = kmalloc(sizeof(int), GFP_KERNEL);
	if (!*vmids || !*perms) {
		kfree(*vmids);
		kfree(*perms);
		return -ENOMEM;
	}
	**vmids = VMID_HLOS;
	**perms = PERM_READ | PERM_WRITE | PERM_EXEC;
	*n = 1;
	return 0;
}
static inline bool mem_buf_dma_buf_exclusive_owner(struct dma_buf *b) { return true; }
#endif
