/* SPDX-License-Identifier: GPL-2.0-only */
/* Hardware fences need a vendor driver; registration always fails here. */
#ifndef _KGSL_COMPAT_MSM_HW_FENCE_H
#define _KGSL_COMPAT_MSM_HW_FENCE_H
#include <linux/dma-fence.h>
#include <linux/err.h>

#define HW_FENCE_CLIENT_ID_CTX0		0
/* Bits no fence ever sets. */
#define MSM_HW_FENCE_FLAG_ENABLED_BIT	62
#define MSM_HW_FENCE_FLAG_SIGNALED_BIT	63

struct msm_hw_fence_mem_addr { void *virtual_addr; phys_addr_t device_addr; u64 size; void *mem_data; };
struct msm_hw_fence_create_params { struct dma_fence *fence; u64 *handle; };
struct msm_hw_fence_hfi_queue_table_header { u32 version; u32 size; u32 qhdr0_offset; u32 qhdr_size; u32 num_q; u32 num_active_q; };
struct msm_hw_fence_hfi_queue_header { u32 status; u32 start_addr; u32 type; u32 queue_size; u32 pkt_size; u32 pkt_drop_cnt; u32 rx_wm; u32 tx_wm; u32 rx_req; u32 tx_req; u32 rx_irq_status; u32 tx_irq_status; u32 read_index; u32 write_index; };

static inline void *msm_hw_fence_register(int id, struct msm_hw_fence_mem_addr *m) { return ERR_PTR(-EOPNOTSUPP); }
static inline int msm_hw_fence_deregister(void *h) { return 0; }
static inline int msm_hw_fence_create(void *h, struct msm_hw_fence_create_params *p) { return -EOPNOTSUPP; }
static inline int msm_hw_fence_destroy(void *h, struct dma_fence *f) { return 0; }
static inline int msm_hw_fence_wait_update_v2(void *h, struct dma_fence **f, u64 *hs, u64 *d, u32 n, bool r) { return -EOPNOTSUPP; }
static inline int msm_hw_fence_update_txq(void *h, u64 handle, u64 flags, u32 err) { return -EOPNOTSUPP; }
static inline int msm_hw_fence_trigger_signal(void *h, u32 tx, u32 rx, u32 sig) { return -EOPNOTSUPP; }
#endif
