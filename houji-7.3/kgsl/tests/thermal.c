// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>

enum { OK, CX, GX, ACTION, MASTER, GDSC, SYSFS, NOTIFY, WORKER, REQUEST, COOLING, END };
static int fail, shared, positive, cx, gmu, gx, gdsc, subscribed, worker, cooling, runtime;
struct device_node { int tag; };
struct platform_device { struct { struct device_node *of_node; } dev; };
struct kgsl_pwrctrl {
	int *cx_pd, *gmu_cx_pd, *gx_pd, *cx_regulator;
	int sysfs_thermal_req, pmqos_max_freq, thermal_pwrlevel, pmqos_max_pwrlevel;
	int *cooling_worker, *cooling_dev, cooling_work, power_flags, rt_pwrlevel_hint;
	struct { int notifier_call; } nb_max;
};
struct kgsl_device { struct kgsl_pwrctrl pwrctrl; struct platform_device *pdev; };
static struct platform_device platform;
static struct kgsl_device gpu = { .pdev = &platform };
static struct kgsl_pwrctrl *p = &gpu.pwrctrl;
static void (*release)(void *);
static int error;
#define IS_ERR(x) ((x) == &error)
#define IS_ERR_OR_NULL(x) (!(x) || IS_ERR(x))
#define PTR_ERR(x) (assert(IS_ERR(x)), -EIO)
#define dev_err(...) ((void)0)
#define INVALID_DCVS_IDX -1
#define pmqos_max_notifier_call 1
#define sysfs_remove_bin_file(...) ((void)0)
#define pm_runtime_enable(d) do { assert(!runtime); runtime = 1; } while (0)
#define pm_runtime_disable(d) do { assert(runtime); runtime = 0; } while (0)
#define kgsl_register_gdsc_notifier(d) (assert(cx && !gdsc), fail == GDSC ? -EIO : (gdsc = 1, 0))
#define dev_pm_genpd_remove_notifier(d) do { assert(gdsc && cx); gdsc = 0; } while (0)
#define dev_pm_qos_request_active(r) (*(r))
#define dev_pm_qos_add_request(d,r,t,v) acquire(r)
#define dev_pm_qos_remove_request(r) drop(r)
#define dev_pm_qos_add_notifier(d,n,t) (assert(!subscribed), fail == NOTIFY ? -EIO : (subscribed = 1, 0))
#define dev_pm_qos_remove_notifier(d,n,t) drop(&subscribed)
#define kthread_run_worker(a,b) (assert(subscribed && !worker), fail == WORKER ? &error : &(worker))
#define kthread_init_work(w,f) do { assert(!worker); worker = 1; } while (0)
#define sched_set_fifo(t) assert(worker)
#define kthread_destroy_worker(w) do { assert(!subscribed && !cooling); drop(w); } while (0)
#define thermal_of_cooling_device_register(np,i,n,d,o) \
	(assert((np) == platform.dev.of_node && *(n) && worker && !cooling), \
	 fail == COOLING ? &error : (cooling = 1, &cooling))
#define thermal_cooling_device_unregister(c) do { assert(worker && !subscribed); drop(c); } while (0)
#define dev_pm_domain_detach(pd,s) do { assert(!gdsc && !subscribed && !worker); drop(pd); } while (0)
#define devm_add_action_or_reset(d,fn,arg) \
	(fail == ACTION ? (fn(arg), -ENOMEM) : (release = fn, 0))

static int acquire(int *req)
{
	assert(!*req && gdsc);
	if (fail == (req == &p->sysfs_thermal_req ? SYSFS : REQUEST)) return -EIO;
	*req = 1;
	return positive;
}
static void drop(int *val)
{
	assert(*val == 1);
	*val = 0;
}
static int kgsl_pwrctrl_probe_cx_gdsc(struct kgsl_device *d, struct platform_device *pd)
{
	assert(d == &gpu && pd == &platform && !cx && !gmu);
	if (fail == CX) return -EIO;
	cx = 1;
	gmu = !shared;
	p->cx_pd = &cx;
	p->gmu_cx_pd = shared ? &cx : &gmu;
	return 0;
}
static int kgsl_pwrctrl_probe_gx_gdsc(struct kgsl_device *d, struct platform_device *pd)
{
	assert(d == &gpu && pd == &platform && cx && !gx);
	if (fail == GX) return -EIO;
	p->gx_pd = &gx;
	gx = 1;
	return 0;
}

#include "thermal.inc"

static void run(int fault)
{
	fail = fault;
	assert(!release);
	int rc = kgsl_pwrctrl_probe_gdscs(&gpu, &platform);
	assert((rc < 0) == (fault >= CX && fault <= ACTION));
	if (!rc && fail != MASTER) {
		rc = kgsl_pwrctrl_init(&gpu);
		assert((rc == 0) == (fault == OK || fault == SYSFS));
		if (!rc) {
			assert(runtime && worker && gdsc && subscribed && cooling && p->pmqos_max_freq);
			kgsl_pwrctrl_close(&gpu);
		}
	}
	if (release) release(p);
	release = NULL;
	assert(!cx && !gmu && !gx && !gdsc && !subscribed && !worker && !cooling && !runtime);
	assert(!p->cx_pd && !p->gmu_cx_pd && !p->gx_pd && !p->cooling_worker);
	assert(!p->pmqos_max_freq && !p->sysfs_thermal_req);
}
int main(void)
{
	int count = 0;
	for (shared = 0; shared < 2; shared++)
		for (positive = 0; positive < 2; positive++)
			for (int i = 0; i < END; i++) {
				run(i);
				run(OK);
				count++;
			}
	printf("PASS KGSL power domains, thermal and PM QoS: %d cases plus rebind\n", count);
	return 0;
}
