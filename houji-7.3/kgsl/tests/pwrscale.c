// SPDX-License-Identifier: GPL-2.0-only
/* Host test. No hardware access. Run queued callbacks during destruction. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

struct device { int kobj; };
struct platform_device { struct device dev; };
struct devfreq { struct device dev; int lock, live, calls; };
struct work_struct { void (*fn)(struct work_struct *); };
struct kthread_work { void (*fn)(struct kthread_work *); };
struct worker { int *task; };
struct msm_adreno_extended_profile { int profile; };
struct kgsl_pwrscale {
	struct devfreq *devfreqptr, *bus_devfreq;
	struct device busmondev;
	struct msm_adreno_extended_profile gpu_profile;
	bool enabled, devfreq_ready, devfreq_link;
	int next_governor_call, freq_table[2];
	int *devfreq_wq;
	struct worker *devfreq_notify_worker;
	struct work_struct devfreq_suspend_ws, devfreq_resume_ws;
	struct kthread_work devfreq_notify_work;
};
struct kgsl_device { struct kgsl_pwrscale pwrscale; struct device *dev; int mutex; };
static struct { struct { int num; } bus; } adreno_tz_data;
static struct device dev;
static struct platform_device platform;
static struct kgsl_device gpu = { .dev = &dev };
static struct kgsl_pwrscale *const p = &gpu.pwrscale;
static struct devfreq df, bus;
static int task;
static struct worker worker = { .task = &task };
static int wq, thread, gov, link_owned, pending, monitor, fault;
enum { OK, WQ, THREAD, GOV, DEV_ERR, DEV_NULL, BUS, LINK, END };

#define container_of(w, type, member) ((type *)((char *)(w) - offsetof(type, member)))
#define mutex_lock(m) do { assert(!*(m)); *(m) = 1; } while (0)
#define mutex_unlock(m) do { assert(*(m)); *(m) = 0; } while (0)
#define kgsl_mutex_lock mutex_lock
#define kgsl_mutex_unlock mutex_unlock

static void update_devfreq(struct devfreq *d)
{
	assert(d && d->live && d->lock && !gpu.mutex);
	d->calls++;
}

static void devfreq_suspend_device(struct devfreq *d)
{
	assert(d && d->live && !gpu.mutex);
	d->calls++;
}
#define devfreq_resume_device devfreq_suspend_device
#include "callbacks.inc"

#define ERR ((void *)(intptr_t)-EINVAL)
#define IS_ERR(x) ((x) == ERR)
#define IS_ERR_OR_NULL(x) (!(x) || IS_ERR(x))
#define PTR_ERR(x) ((int)(intptr_t)(x))
#define dev_err(...) ((void)0)
#define dev_warn(...) ((void)0)
#define INIT_WORK(w, f) do { assert(!p->enabled && !p->devfreq_ready); (w)->fn = (f); } while (0)
#define kthread_init_work INIT_WORK
#define sched_set_fifo(t) assert((t) == &task && thread)
#define ktime_add_us(t, delta) 10
#define create_freezable_workqueue(name) (fault == WQ ? NULL : (wq = 1, &wq))
#define kthread_run_worker(flags, name) (fault == THREAD ? ERR : (thread = 1, &worker))
#define msm_adreno_tz_init() (fault == GOV ? -EIO : (gov = 1, 0))
#define msm_adreno_tz_exit() do { assert(gov && !df.live); gov = 0; } while (0)
#define sysfs_create_link(a,b,c) (fault == LINK ? -EEXIST : (link_owned = 1, 0))
#define sysfs_remove_link(a,b) do { assert(link_owned && df.live); link_owned = 0; } while (0)
#define devfreq_gpubw_exit() assert(!bus.live && monitor)
#define dev_pm_opp_remove_all_dynamic(d) assert((d) == &p->busmondev && monitor)
#define device_unregister(d) do { assert((d) == &p->busmondev && monitor); monitor = 0; } while (0)

static struct devfreq *devfreq_add_device(struct device *d, int *profile, const char *name, void *data)
{
	assert(d == &platform.dev && profile == &p->gpu_profile.profile && data == &adreno_tz_data);
	assert(!strcmp(name, "powersave") && gov && thread && wq && !p->enabled && !p->devfreq_ready);
	if (fault == DEV_ERR) return ERR;
	if (fault == DEV_NULL) return NULL;
	df.live = 1;
	return &df;
}

static void pwrscale_busmon_create(struct kgsl_device *device, struct platform_device *pdev, int *table)
{
	assert(device == &gpu && pdev == &platform && table == p->freq_table);
	assert(!p->enabled && !p->devfreq_ready && df.live);
	if (fault != BUS) {
		monitor = bus.live = 1;
		p->bus_devfreq = &bus;
	}
}

static void kthread_destroy_worker(struct worker *w)
{
	assert(thread && w == &worker && !gpu.mutex && !p->enabled && !p->devfreq_ready);
	if (pending & 1) p->devfreq_notify_work.fn(&p->devfreq_notify_work);
	thread = 0;
}

static void destroy_workqueue(int *q)
{
	assert(wq && q == &wq && !thread && !gpu.mutex && !p->enabled && !p->devfreq_ready);
	if (pending & 2) p->devfreq_suspend_ws.fn(&p->devfreq_suspend_ws);
	if (pending & 4) p->devfreq_resume_ws.fn(&p->devfreq_resume_ws);
	wq = 0;
}

static void devfreq_remove_device(struct devfreq *d)
{
	assert(d && d->live && !wq && !thread && !link_owned && !d->lock);
	assert(d == &bus || (d == &df && !bus.live && !monitor));
	d->live = 0;
}

#include "resource.inc"

static void empty(void)
{
	assert(!wq && !thread && !gov && !monitor && !df.live && !bus.live && !link_owned);
	assert(!p->enabled && !p->devfreq_ready && !p->devfreq_link);
	assert(!p->devfreqptr && !p->bus_devfreq && !p->devfreq_notify_worker && !p->devfreq_wq);
}

static void exercise(int fail, int with_bus, int queued)
{
	empty();
	fault = fail;
	pending = df.calls = bus.calls = 0;
	adreno_tz_data.bus.num = with_bus;
	kgsl_pwrscale_tz_init(&gpu, &platform, "powersave");
	if (fail >= WQ && fail <= DEV_NULL) {
		empty();
	} else {
		assert(p->enabled && p->devfreq_ready && p->devfreqptr == &df);
		assert(p->devfreq_link == (fault != LINK));
		assert(!!p->bus_devfreq == (with_bus && fault != BUS));
		assert(p->devfreq_notify_work.fn && p->devfreq_suspend_ws.fn && p->devfreq_resume_ws.fn);
		pending = queued;
	}
	quiesce(&gpu);
	kgsl_pwrscale_tz_close(&gpu);
	empty();
	kgsl_pwrscale_tz_close(&gpu);
	empty();
	int count = __builtin_popcount((unsigned)pending);
	assert(df.calls == count && bus.calls == (with_bus && fault != BUS ? count : 0));
}

int main(void)
{
	int cases = 0;
	for (int i = 0; i < END; i++)
		for (int b = 0; b < 2; b++)
			for (int q = 0; q < 8; q++) {
				exercise(i, b, q);
				exercise(OK, !b, 7);
				cases++;
			}
	printf("PASS KGSL host DCVS: %d combinations, each followed by rebind\n", cases);
	return 0;
}
