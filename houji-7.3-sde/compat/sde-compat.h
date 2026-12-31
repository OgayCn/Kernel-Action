/* SPDX-License-Identifier: GPL-2.0-only */
/* Force-included into every display source file; see build.sh. */
#ifndef _SDE_COMPAT_H
#define _SDE_COMPAT_H
#include <linux/debugfs.h>
#include <linux/dma-fence-array.h>
#include <linux/of_platform.h>
#include <linux/pinctrl/consumer.h>
#include <linux/platform_device.h>
#include <linux/slab.h>
#include <linux/string.h>
#include <linux/timer.h>
#include <linux/vmalloc.h>
#include <drm/drm_atomic.h>
#include <drm/drm_atomic_state_helper.h>
#include <drm/drm_client_event.h>
#include <drm/drm_mipi_dsi.h>
#include <drm/drm_panel.h>
#include <drm/drm_print.h>

/* 7.3 renamed the global atomic state; nothing else changed about it. */
#define drm_atomic_state			drm_atomic_commit
#define drm_atomic_state_alloc			drm_atomic_commit_alloc
#define drm_atomic_state_init			drm_atomic_commit_init
#define drm_atomic_state_get			drm_atomic_commit_get
#define drm_atomic_state_put			drm_atomic_commit_put
#define drm_atomic_state_clear			drm_atomic_commit_clear
#define drm_atomic_state_default_clear		drm_atomic_commit_default_clear
#define drm_atomic_state_default_release	drm_atomic_commit_default_release

/* No caller here uses the result, in which the two differ. */
#define strlcpy(dst, src, size)	((void)strscpy(dst, src, size))
#define del_timer_sync(t)	timer_delete_sync(t)
/* Without the FMODE_LSEEK bit a file cannot be seeked, no function needed. */
#define no_llseek		NULL
/* Every ioctl runs unlocked now. */
#define DRM_UNLOCKED		0
/* The SM8650 always has its SMMU; upstream has no such query any more. */
#define iommu_present(bus)	true

static inline int mipi_dsi_dcs_set_tear_off(struct mipi_dsi_device *dsi)
{
	struct mipi_dsi_multi_context ctx = { .dsi = dsi };

	mipi_dsi_dcs_set_tear_off_multi(&ctx);
	return ctx.accum_err;
}

/*
 * A signalled fence may lose its ops at any time, so everything about a
 * fence that is not ours has to be read under RCU. Call with it held.
 */
static inline const char *sde_compat_driver_name(struct dma_fence *f)
{
	const char __rcu *name = dma_fence_driver_name(f);

	return rcu_dereference(name);
}

static inline const char *sde_compat_timeline_name(struct dma_fence *f)
{
	const char __rcu *name = dma_fence_timeline_name(f);

	return rcu_dereference(name);
}

/* What the fence's driver says, without signalling the fence. */
static inline unsigned int sde_compat_fence_signaled(struct dma_fence *f)
{
	const struct dma_fence_ops *ops;

	if (dma_fence_test_signaled_flag(f))
		return 1;
	ops = rcu_dereference(f->ops);
	return ops && ops->signaled ? ops->signaled(f) : 0xffffffff;
}
#endif
