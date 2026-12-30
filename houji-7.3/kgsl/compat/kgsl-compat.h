/* SPDX-License-Identifier: GPL-2.0-only */
/* Force-included into every KGSL source file; see build.sh. */
#ifndef _KGSL_COMPAT_H
#define _KGSL_COMPAT_H
#ifndef __ASSEMBLY__
#include <linux/delay.h>
#include <linux/dma-fence.h>
#include <linux/dma-map-ops.h>
#include <linux/mm.h>
#include "linux/qcom_scm.h"
#include "linux/qcom-io-pgtable.h"
#include "linux/qcom-iommu-util.h"

/* struct page is virtually contiguous on arm64, so upstream dropped this. */
#ifndef nth_page
#define nth_page(page, n)	((page) + (n))
#endif

/*
 * Bring-up only: level 0 goes to the screen and ramoops at once, so the last
 * line survives a hard reset. Capped per source file.
 */
#define houji_step(what) do {						\
	if (houji_steps < 150) {					\
		houji_steps++;						\
		printk(KERN_EMERG "KGSL-STEP: %s:%d %s\n",		\
			__func__, __LINE__, what);			\
		mdelay(3);						\
	}								\
} while (0)
static int houji_steps __maybe_unused;

/* Vendor-only hints with no upstream meaning. */
#define QCOM_ICC_TAG_PERF_MODE	0
#define IOMMU_SYS_CACHE_NWA	0
#define qcom_clk_dump(...)	do { } while (0)

/*
 * A signalled fence may lose its ops at any time, so names have to be read
 * under RCU through the core helpers.
 */
static inline const char *kgsl_compat_timeline_name(struct dma_fence *f)
{
	const char __rcu *name = dma_fence_timeline_name(f);

	return rcu_dereference(name);
}

static inline int kgsl_compat_fence_name(struct dma_fence *f, char *buf, int size)
{
	const char __rcu *driver;
	int len;

	rcu_read_lock();
	driver = dma_fence_driver_name(f);
	len = scnprintf(buf, size, "%s %s", rcu_dereference(driver),
			kgsl_compat_timeline_name(f));
	rcu_read_unlock();
	return len;
}

/* Ask the fence's driver whether it is done, without signalling it. */
static inline bool kgsl_compat_fence_done(struct dma_fence *f)
{
	const struct dma_fence_ops *ops;
	bool done;

	rcu_read_lock();
	ops = rcu_dereference(f->ops);
	done = ops && ops->signaled && ops->signaled(f);
	rcu_read_unlock();
	return done;
}
#endif
#endif
