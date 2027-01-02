// SPDX-License-Identifier: GPL-2.0-only
/* Compile-only N3 message pool. No registration API for external DMA buffers. */
#include <linux/err.h>
#include <linux/firmware/qcom/qcom_scm.h>
#include <linux/firmware/qcom/qcom_tzmem.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/qtee_shmbridge.h>
#include <linux/sizes.h>
#include <linux/string.h>

/* Keep the fixed limit of the normal downstream pool. */
#define HOUJI_POOL_SIZE SZ_512K
static struct qcom_tzmem_pool *messages;

static int __init houji_pool_start(void)
{
	const struct qcom_tzmem_pool_config cfg = {
		.policy = QCOM_TZMEM_POLICY_STATIC,
		.initial_size = HOUJI_POOL_SIZE,
		.max_size = HOUJI_POOL_SIZE,
	};
	struct qcom_tzmem_pool *pool;

	if (!qcom_scm_is_available())
		return -ENODEV;
	if (!qcom_tzmem_bridge_active())
		return -EOPNOTSUPP;
	pool = qcom_tzmem_pool_new(&cfg);
	if (IS_ERR(pool))
		return PTR_ERR(pool);
	messages = pool;
	return 0;
}

static void __exit houji_pool_stop(void)
{
	qcom_tzmem_pool_free(messages);
	messages = NULL;
}

/* The caller owns the descriptor exclusively until release. */
int32_t qtee_shmbridge_allocate_shm(size_t size, struct qtee_shm *shm)
{
	phys_addr_t addr;
	void *ptr;

	if (IS_ERR_OR_NULL(shm) || !size)
		return -EINVAL;
	if (size > HOUJI_POOL_SIZE)
		return -E2BIG;
	if (!messages || !try_module_get(THIS_MODULE))
		return -ENODEV;
	size = PAGE_ALIGN(size);
	ptr = qcom_tzmem_alloc(messages, size, GFP_KERNEL);
	if (!ptr) {
		module_put(THIS_MODULE);
		return -ENOMEM;
	}
	addr = qcom_tzmem_to_phys(ptr);
	if (!addr || !PAGE_ALIGNED(addr) || !PAGE_ALIGNED(ptr)) {
		qcom_tzmem_free(ptr);
		module_put(THIS_MODULE);
		return -EIO;
	}
	memset(ptr, 0, size);
	*shm = (struct qtee_shm){ .vaddr = ptr, .paddr = addr, .size = size };
	return 0;
}
EXPORT_SYMBOL_GPL(qtee_shmbridge_allocate_shm);

void qtee_shmbridge_free_shm(struct qtee_shm *shm)
{
	void *ptr;

	if (IS_ERR_OR_NULL(shm) || !shm->vaddr)
		return;
	ptr = shm->vaddr;
	memzero_explicit(ptr, shm->size);
	*shm = (struct qtee_shm){};
	qcom_tzmem_free(ptr);
	module_put(THIS_MODULE);
}
EXPORT_SYMBOL_GPL(qtee_shmbridge_free_shm);

module_init(houji_pool_start);
module_exit(houji_pool_stop);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Compile-only N3 shared message pool");
