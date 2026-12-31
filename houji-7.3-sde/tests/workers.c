// SPDX-License-Identifier: GPL-2.0-only
/* Host model. A worker that never started cannot receive or flush work. */
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <errno.h>
#define IS_ENABLED(c) 0
#define LINUX_VERSION_CODE 703
#define KERNEL_VERSION(a,b,c) (100*(a)+(b))
#define DISP_DEV_ERR(...) ((void)0)
#define SDE_ERROR(...) ((void)0)
#define MAX 4

struct worker { bool running, pending; };
struct drm_device { struct msm_drm_private *dev_private; };
struct device { struct drm_device *drm; };
struct thread { int crtc_id; struct worker worker, *thread; struct drm_device *dev; };
struct crtc { struct { int id; } base; };
struct msm_kms;
struct callbacks {
	void (*irq_uninstall)(struct msm_kms *);
	void (*debugfs_destroy)(struct msm_kms *);
	void (*destroy)(struct msm_kms *);
};
struct msm_kms { struct callbacks *funcs; int irq; bool irq_prepared; };
struct msm_drm_private {
	int num_crtcs;
	struct crtc *crtcs[MAX];
	struct thread disp_thread[MAX], event_thread[MAX];
	struct worker pp_event_worker, *pp_event_thread, *thread_priority_work;
	struct msm_kms *kms;
	bool registered;
};
static int fail, started, live, applied;
static bool irq, callbacks, registered, shutdown_done, modes;
static struct worker error;
#define IS_ERR(t) ((t) == &error)
#define PTR_ERR(t) (-ENOMEM)
#define kthread_init_worker(w) assert(!(w)->running)
#define kthread_run(fn,w,...) start(w)
#define kthread_init_work(p,fn) assert(!*(p))
#define kthread_queue_work(w,p) do { assert((w)->running); *(p) = (w); } while (0)
#define kthread_flush_work(p) do { assert(*(p)); *(p) = NULL; applied++; } while (0)
static struct worker *start(struct worker *w)
{
	if (++started == fail)
		return &error;
	w->running = true;
	live++;
	return w;
}
static void kthread_flush_worker(struct worker *w)
{
	assert(w->running);
	w->pending = false;
}
static void kthread_stop(struct worker *w)
{
	assert(w->running && !irq && !w->pending && modes);
	w->running = false;
	live--;
}

#define to_platform_device(dev) ((struct platform_device *)(dev))
#define platform_get_drvdata(p) (((struct device *)(p))->drm)
#define flush_workqueue(w) ((void)0)
#define pm_runtime_get_sync(d) ((void)0)
#define drm_kms_helper_poll_fini(d) ((void)0)
#define sde_dbg_destroy() ((void)0)
#define debugfs_remove_recursive(d) ((void)0)
#define irq_set_affinity_notifier(n,p) assert(irq)
static void drm_dev_unregister(struct drm_device *d)
{
	assert(registered && modes && irq);
	registered = false;
}
static void drm_atomic_helper_shutdown(struct drm_device *d)
{
	assert(!registered && modes && irq && live == d->dev_private->num_crtcs * 2 + 1);
	shutdown_done = true;
}
static void free_irq(int n, struct drm_device *d)
{
	assert(n == 184 && irq && callbacks && !registered);
	/* The final interrupt can already have queued frame and PP work. */
	struct msm_drm_private *p = d->dev_private;
	p->pp_event_worker.pending = true;
	for (int i = 0; i < p->num_crtcs; i++)
		p->event_thread[i].worker.pending = true;
	irq = false;
}
static void release_irq(struct msm_kms *k)
{
	assert(!irq && callbacks);
	callbacks = false;
}
static void drm_mode_config_cleanup(struct drm_device *d)
{
	assert(modes && !registered && !live && !irq && !callbacks);
	modes = false;
}
static void debugfs_destroy(struct msm_kms *k) {}
static void destroy(struct msm_kms *k) { assert(!modes && !live); }

#include "workers.inc"

static void run(int count, int failed_worker, int stage)
{
	struct callbacks ops = { release_irq, debugfs_destroy, destroy };
	struct msm_kms kms = { .funcs = &ops };
	struct msm_drm_private p = { .num_crtcs = count, .kms = &kms };
	struct drm_device drm = { &p };
	struct device dev = { &drm };
	struct crtc crtc[MAX] = {0};
	for (int i = 0; i < count; i++)
		p.crtcs[i] = &crtc[i];
	fail = failed_worker;
	started = live = applied = 0;
	modes = true;
	shutdown_done = false;
	int rc = msm_drm_display_thread_create(&p, &drm, &dev);
	assert(rc == (fail ? -ENOMEM : 0));
	assert(applied == live && live == (fail ? fail - 1 : count * 2 + 1));
	callbacks = kms.irq_prepared = stage >= 1;
	irq = stage >= 2;
	kms.irq = irq ? 184 : 0;
	registered = p.registered = stage >= 3;
	msm_atomic_flush_display_threads(&p);
	assert(!msm_drm_uninit(&dev));
	assert(!live && !p.pp_event_thread && !irq && !callbacks && !modes && !p.kms);
	assert(shutdown_done == (stage >= 3));
	for (int i = 0; i < count; i++)
		assert(!p.disp_thread[i].thread && !p.event_thread[i].thread);
}

int main(void)
{
	for (int n = 1; n <= MAX; n++) {
		for (int i = 1; i <= 2 * n + 1; i++)
			run(n, i, 0);
		/* vblank init, IRQ request, registration, and post-registration. */
		for (int stage = 0; stage <= 3; stage++)
			run(n, 0, stage);
	}
	puts("PASS: 24 worker creation failures and 16 display rollback cases");
	return 0;
}
