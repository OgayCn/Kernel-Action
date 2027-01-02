// SPDX-License-Identifier: GPL-2.0-only
/* No KGSL binding, clocks, registers, firmware, voltage or bus operations. */
#include <linux/devfreq-governor.h>
#include <linux/kthread.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/pm_opp.h>
#include <linux/pm_qos.h>
#include <linux/thermal.h>

enum { KGSL_CONSTRAINT_PWRLEVEL = 1, KGSL_CONSTRAINT_PWR_MAX, KGSL_CONSTRAINT_PWR_MIN };
enum { GPU_PWRLEVEL_OP_THERMAL, INVALID_DCVS_IDX, KGSL_STATE_ACTIVE };
struct kgsl_pwr_constraint { u32 type, sub_type; };
struct kgsl_pwrctrl {
	struct { u32 gpu_freq; } pwrlevels[8];
	unsigned int num_pwrlevels, active_pwrlevel, min_pwrlevel, max_pwrlevel;
	u32 pmqos_max_pwrlevel, thermal_pwrlevel, rt_pwrlevel_hint;
	struct notifier_block nb_max;
	struct kthread_worker *cooling_worker;
	struct kthread_work cooling_work;
	struct kgsl_pwr_constraint constraint;
};
struct kgsl_device;
struct fake_ops {
	bool (*is_first_boot_done)(struct kgsl_device *);
	int (*gmu_based_dcvs_pwr_ops)(struct kgsl_device *, int, int);
	void (*set_thermal_index)(struct kgsl_device *);
};
struct kgsl_device {
	struct kgsl_pwrscale {
		struct devfreq *devfreqptr;
		bool enabled, devfreq_enabled;
	} pwrscale;
	struct kgsl_pwrctrl pwrctrl;
	struct mutex mutex;
	int state;
	bool host_based_dcvs;
	const struct fake_ops *ftbl;
};
static struct kgsl_device gpu;
static unsigned long busy, total, changes;
static bool unexpected;
static bool started(struct kgsl_device *g) { return g->pwrscale.devfreq_enabled; }
static int host(struct kgsl_device *g, int a, int b) { return -EOPNOTSUPP; }
static void unused_hint(struct kgsl_device *g) { unexpected = true; }
static const struct fake_ops ops = { started, host, unused_hint };
#define kgsl_mutex_lock mutex_lock
#define kgsl_mutex_unlock mutex_unlock
#define trace_kgsl_thermal_constraint(x) ((void)(x))
#include "levels.inc"

static unsigned long kgsl_pwrctrl_active_freq(struct kgsl_pwrctrl *p)
{
	return p->pwrlevels[p->active_pwrlevel].gpu_freq;
}

static void kgsl_pwrctrl_pwrlevel_change(struct kgsl_device *g, unsigned int level)
{
	struct kgsl_pwrctrl *p = &g->pwrctrl;

	if (level >= p->num_pwrlevels || !started(g)) {
		unexpected = true;
		return;
	}
	p->active_pwrlevel = _adjust_pwrlevel(p, level, &p->constraint);
	changes++;
}

#include "targets.inc"

static int sample(struct device *dev, struct devfreq_dev_status *s)
{
	s->current_frequency = kgsl_pwrctrl_active_freq(&gpu.pwrctrl);
	s->busy_time = busy;
	s->total_time = total;
	return 0;
}

static struct devfreq_dev_profile profile = {
	.target = kgsl_devfreq_target,
	.get_cur_freq = kgsl_devfreq_get_cur_freq,
	.get_dev_status = sample,
	.max_state = ARRAY_SIZE(rates),
	.freq_table = rates,
	/* Drive update_devfreq explicitly without a polling race. */
	.polling_ms = 0,
};

static bool step(unsigned long load, unsigned long interval, int index)
{
	struct devfreq *df = gpu.pwrscale.devfreqptr;
	int err;

	busy = load;
	total = interval;
	mutex_lock(&df->lock);
	err = update_devfreq(df);
	mutex_unlock(&df->lock);
	return !err && df->previous_freq == rates[index] &&
		gpu.pwrctrl.active_pwrlevel == index && !unexpected;
}

#include "cooling-guest.h"

#define CHECK(cond) do { if (!(cond)) { \
	pr_err("HOUJI_DF fail line=%d level=%u cap=%u\n", __LINE__, \
		p->active_pwrlevel, p->pmqos_max_pwrlevel); \
	ret = -EINVAL; goto out; } } while (0)

static int __init replay(void)
{
	struct kgsl_pwrctrl *p = &gpu.pwrctrl;
	struct devfreq *df = NULL;
	struct device *dev;
	unsigned long f = 0;
	bool subscribed = false;
	int i, ret = 0;

	if (!of_device_is_compatible(of_root, "linux,dummy-virt"))
		return -ENODEV;
	dev = root_device_register("houji-df-test");
	if (IS_ERR(dev))
		return PTR_ERR(dev);

	mutex_init(&gpu.mutex);
	gpu.host_based_dcvs = true;
	gpu.ftbl = &ops;
	p->rt_pwrlevel_hint = INVALID_DCVS_IDX;
	p->num_pwrlevels = ARRAY_SIZE(rates);
	p->active_pwrlevel = p->min_pwrlevel = 7;
	profile.initial_freq = rates[7];
	CHECK(kgsl_devfreq_target(dev, &f, 0) == -ENODEV);
	CHECK(kgsl_devfreq_get_cur_freq(dev, &f) == -ENODEV);
	dev_set_drvdata(dev, &gpu);
	CHECK(kgsl_devfreq_target(dev, NULL, 0) == -EINVAL);
	CHECK(kgsl_devfreq_get_cur_freq(dev, NULL) == -EINVAL);
	for (i = 0; i < ARRAY_SIZE(rates); i++) {
		p->pwrlevels[i].gpu_freq = rates[i];
		CHECK(!dev_pm_opp_add(dev, rates[i], 0));
	}
	CHECK(!kgsl_devfreq_get_cur_freq(dev, &f) && f == rates[7]);
	f = rates[0];
	CHECK(!kgsl_devfreq_target(dev, &f, 0) && f == rates[7] && !changes);
	p->nb_max.notifier_call = pmqos_max_notifier_call;
	CHECK(pmqos_max_notifier_call(&p->nb_max, 499999, NULL) == NOTIFY_OK);
	CHECK(p->pmqos_max_pwrlevel == 4 && !changes);
	CHECK(pmqos_max_notifier_call(&p->nb_max, PM_QOS_MAX_FREQUENCY_DEFAULT_VALUE,
				       NULL) == NOTIFY_OK && !p->pmqos_max_pwrlevel && !changes);
	CHECK(!dev_pm_qos_add_notifier(dev, &p->nb_max, DEV_PM_QOS_MAX_FREQUENCY));
	subscribed = true;
	df = devfreq_add_device(dev, &profile, DEVFREQ_GOV_SIMPLE_ONDEMAND, NULL);
	CHECK(!IS_ERR_OR_NULL(df));
	gpu.pwrscale.devfreqptr = df;
	gpu.pwrscale.enabled = true;
	f = rates[0];
	CHECK(kgsl_devfreq_target(dev, &f, 0) == -EPROTO && f == rates[7] && !changes);
	gpu.pwrscale.devfreq_enabled = true;
	CHECK(step(91, 100, 0)); /* boost */
	CHECK(step(90, 100, 0)); /* hold */
	CHECK(step(50, 100, 4)); /* 386.36 MHz rounds up to 422 */
	CHECK(step(50, 100, 6));
	CHECK(step(0, 100, 7));
	CHECK(step(0, 0, 0)); /* core's empty sample policy */
	CHECK(dev_pm_qos_update_request(&df->user_max_freq_req, 499999) >= 0);
	CHECK(p->pmqos_max_pwrlevel == 4 && p->active_pwrlevel == 4);
	CHECK(step(100, 100, 4));
	CHECK(dev_pm_qos_update_request(&df->user_min_freq_req, 480000) >= 0);
	CHECK(step(0, 100, 4)); /* no rate in [480,499.999], ceiling wins */
	CHECK(dev_pm_qos_update_request(&df->user_min_freq_req, 0) >= 0);
	CHECK(dev_pm_qos_update_request(&df->user_max_freq_req,
					 PM_QOS_MAX_FREQUENCY_DEFAULT_VALUE) >= 0);
	CHECK(!p->pmqos_max_pwrlevel && step(100, 100, 0));
	CHECK(!dev_pm_opp_disable(dev, rates[4]));
	CHECK(step(50, 100, 3)); /* skip disabled 422 MHz */
	CHECK(!dev_pm_opp_enable(dev, rates[4]));
	p->thermal_pwrlevel = 5;
	CHECK(step(100, 100, 5));
	p->thermal_pwrlevel = 0;
	CHECK(step(100, 100, 0));
	CHECK(dev_pm_qos_update_request(&df->user_max_freq_req, 1) >= 0);
	CHECK(p->pmqos_max_pwrlevel == 7 && step(100, 100, 7));
	CHECK(dev_pm_qos_update_request(&df->user_max_freq_req,
					 PM_QOS_MAX_FREQUENCY_DEFAULT_VALUE) >= 0);
	CHECK(step(100, 100, 0) && !unexpected);
	CHECK(!check_zones());
out:
	if (subscribed)
		dev_pm_qos_remove_notifier(dev, &p->nb_max, DEV_PM_QOS_MAX_FREQUENCY);
	if (!IS_ERR_OR_NULL(df))
		devfreq_remove_device(df);
	dev_pm_opp_remove_all_dynamic(dev);
	root_device_unregister(dev);
	if (!ret)
		pr_info("HOUJI_DF PASS simple_ondemand opp=8 qos thermal early\n");
	return ret;
}

static void __exit done(void) {}
module_init(replay);
module_exit(done);
MODULE_DESCRIPTION("Houji virt-only KGSL devfreq and thermal callback tests");
MODULE_LICENSE("GPL");
