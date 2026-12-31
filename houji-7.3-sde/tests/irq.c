// SPDX-License-Identifier: GPL-2.0-only
/* Run the setup chain with missing IRQ, failed PM and partial allocations. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#define IRQ_NOTCONNECTED 0x80000000u
#define SDE_ERROR(...) ((void)0)
#define SDE_EVT32(...) ((void)0)
#define BUG_ON(x) assert(!(x))
#define spin_lock_init(x) ((void)0)
#define sde_in_trusted_vm(s) false
#define sde_clear_all_irqs(s) ((void)0)
#define sde_disable_all_irqs(s) ((void)0)
#define to_platform_device(p) (p)
#define to_sde_kms(k) ((struct sde_kms *)(k))
#define INIT_LIST_HEAD(p) ((p)->ready = true)
#define atomic_set(p,v) (*(p) = (v))
#define kcalloc(n,s,gfp) allocate(n,s)
#define kfree(p) release(p)
#define irq_set_status_flags(irq,f) assert((irq) == 184)
#define request_irq(irq,fn,f,n,d) request(irq)
#define irq_set_affinity_notifier(i,a) assert(i == 184)
#define enable_irq(i) do { assert((i) == 184 && requested); enabled++; } while (0)
#define disable_irq(i) do { assert((i) == 184 && requested); enabled--; } while (0)
typedef int atomic_t;
struct list_head { bool ready; };
struct msm_kms;
struct ops {
	int (*irq_preinstall)(struct msm_kms *);
	int (*irq_postinstall)(struct msm_kms *);
	void (*irq_uninstall)(struct msm_kms *);
};
struct msm_kms { struct ops *funcs; int irq; bool irq_prepared; };
struct msm_drm_private { struct msm_kms *kms; };
struct drm_device { struct msm_drm_private *dev_private; void *dev; };
struct hw { int sde_irq_map_size; };
struct sde_kms {
	struct msm_kms base;
	struct drm_device *dev;
	struct hw *hw_intr;
	int irq_num;
	bool irq_enabled;
	struct {
		int total_irqs;
		struct list_head *irq_cb_tbl;
		atomic_t *enable_counts, *irq_counts;
	} irq_obj;
};
static int fault, allocs, active, requested, pm, enabled;
static int platform_get_irq(void *d, int n) { return fault == 1 ? -ENXIO : 184; }
static int pm_runtime_resume_and_get(void *d)
{
	if (fault == 2) return -EIO;
	pm++;
	return 0;
}
static void pm_runtime_put_sync(void *d) { assert(pm == 1); pm--; }
static void *allocate(int n, int size)
{
	if (++allocs + 2 == fault) return NULL;
	active++;
	return calloc(n, size);
}
static void release(void *p)
{
	if (p) { active--; free(p); }
}
static int request(int n)
{
	assert(n == 184 && active == 3 && !pm);
	if (fault == 6) return -EBUSY;
	requested++;
	return 0;
}
static void free_irq(int n, struct drm_device *dev)
{
	assert(n == 184 && requested == 1 && active == 3);
	requested--;
}
static int post(struct msm_kms *k) { return fault == 7 ? -EIO : 0; }
static void uninstall(struct msm_kms *k)
{
	struct sde_kms *s = to_sde_kms(k);
	assert(!requested && active == 3);
	for (int i = 0; i < 4; i++) assert(s->irq_obj.irq_cb_tbl[i].ready);
	release(s->irq_obj.irq_cb_tbl);
	release(s->irq_obj.irq_counts);
	release(s->irq_obj.enable_counts);
}

#include "irq.inc"

int main(void)
{
	const int outcomes[] = { 0, -ENXIO, -EIO, -ENOMEM, -ENOMEM, -ENOMEM, -EBUSY, -EIO };
	for (fault = 0; fault <= 7; fault++) {
		struct ops ops = { sde_irq_preinstall, post, uninstall };
		struct hw hw = {4};
		struct sde_kms s = { .base.funcs = &ops, .hw_intr = &hw };
		struct msm_drm_private p = { &s.base };
		struct drm_device d = { &p, &hw };
		s.dev = &d;
		allocs = 0;
		sde_irq_update(&s.base, true);
		assert(!enabled && s.irq_enabled);
		assert(msm_irq_install(&d, 184) == outcomes[fault]);
		assert(s.base.irq_prepared == (fault == 0 || fault >= 6));
		assert(!pm && requested == (fault == 0));
		if (!fault) {
			sde_irq_update(&s.base, false);
			sde_irq_update(&s.base, true);
		}
		msm_irq_uninstall(&d);
		msm_irq_uninstall(&d);
		sde_irq_update(&s.base, false);
		assert(!active && !enabled && !requested && !s.base.irq_prepared && !s.base.irq);
	}
	puts("PASS: SDE IRQ setup, 7 failures and repeated cleanup");
	return 0;
}
