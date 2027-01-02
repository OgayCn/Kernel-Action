/* SPDX-License-Identifier: GPL-2.0-only */
/* Synthetic sensor inputs only. No register, clock or firmware operations. */
#include <linux/thermal.h>

static int samples[8];
static unsigned int measurements;

static int sensor_temp(struct thermal_zone_device *tz, int *temp)
{
	int *value = thermal_zone_device_priv(tz);

	*temp = READ_ONCE(*value);
	return 0;
}

static const struct thermal_zone_device_ops sensor_ops = {
	.get_temp = sensor_temp,
};
static const struct thermal_cooling_device_ops cooler_ops = {
	.get_max_state = kgsl_cooling_get_max_state,
	.get_cur_state = kgsl_cooling_get_cur_state,
	.set_cur_state = kgsl_cooling_set_cur_state,
};

struct trip_list {
	struct thermal_trip *items[3];
	unsigned int count;
};

static int save_trip(struct thermal_trip *trip, void *arg)
{
	struct trip_list *list = arg;

	if (list->count >= ARRAY_SIZE(list->items))
		return -EOVERFLOW;
	list->items[list->count++] = trip;
	return 0;
}

static int check_binding(struct thermal_zone_device *zone,
			 struct thermal_cooling_device *cd, bool active)
{
	struct trip_list list = {};
	int i, matches = 0;

	/* The binding query takes the zone mutex itself, outside the iterator. */
	if (thermal_zone_for_each_trip(zone, save_trip, &list) || list.count != 3)
		return -EINVAL;
	for (i = 0; i < list.count; i++) {
		struct thermal_trip *trip = list.items[i];
		bool bound = thermal_trip_is_bound_to_cdev(zone, trip, cd);

		if (bound != (active && trip->type == THERMAL_TRIP_PASSIVE))
			return -EINVAL;
		matches += bound;
	}
	return matches == active ? 0 : -EINVAL;
}

static int measure(struct thermal_zone_device **zones, int id, int value, int level)
{
	struct kgsl_pwrctrl *p = &gpu.pwrctrl;
	unsigned int expected = max_t(u32, level, READ_ONCE(p->pmqos_max_pwrlevel));

	if (value < 25000 || value > 102000)
		return -ERANGE;
	WRITE_ONCE(samples[id], value);
	thermal_zone_device_update(zones[id], THERMAL_EVENT_UNSPECIFIED);
	kthread_flush_worker(p->cooling_worker);
	/* Before asking for full load, verify that the worker itself throttled. */
	if (READ_ONCE(p->thermal_pwrlevel) != level || p->active_pwrlevel < expected ||
	    !step(100, 100, expected)) {
		pr_err("HOUJI_COOL fail sensor=%d sample=%d want=%d limit=%u level=%u\n",
		       id, value, level, p->thermal_pwrlevel, p->active_pwrlevel);
		return -EINVAL;
	}
	measurements++;
	return 0;
}

static int exercise_zones(struct thermal_zone_device **zones, struct thermal_cooling_device *cd)
{
	struct dev_pm_qos_request *cap = &gpu.pwrscale.devfreqptr->user_max_freq_req;
	int i;

	if (cd->ops->set_cur_state(cd, ARRAY_SIZE(rates)) != -EINVAL)
		return -EINVAL;
	/* Cross the passive threshold on each independent input. */
	for (i = 0; i < ARRAY_SIZE(samples); i++)
		if (measure(zones, i, 94999, 0) || measure(zones, i, 95000, 1) ||
		    measure(zones, i, 94500, 1) || measure(zones, i, 93999, 0) ||
		    measure(zones, i, 25000, 0))
			return -EINVAL;

	/* A second zone must not release the first zone's vote. */
	if (measure(zones, 0, 96000, 1) || measure(zones, 7, 96000, 2) ||
	    measure(zones, 7, 25000, 1) || measure(zones, 0, 25000, 0))
		return -EINVAL;
	for (i = 1; i <= 7; i++)
		if (measure(zones, 3, 94000 + i * 1000, i))
			return -EINVAL;
	if (measure(zones, 3, 102000, 7) || measure(zones, 3, 25000, 0))
		return -EINVAL;
	/* Exercise release in both orders while the governor requests full load. */
	if (dev_pm_qos_update_request(cap, 499999) < 0 || !step(100, 100, 4) ||
	    measure(zones, 2, 96000, 1) || measure(zones, 2, 25000, 0) ||
	    !step(100, 100, 4) || measure(zones, 6, 96000, 1) ||
	    dev_pm_qos_update_request(cap, PM_QOS_MAX_FREQUENCY_DEFAULT_VALUE) < 0 ||
	    !step(100, 100, 1) || measure(zones, 6, 25000, 0))
		return -EINVAL;
	pr_info("HOUJI_COOL PASS step_wise samples=%u zones=8 overlap saturation recovery qos\n",
		measurements);
	return 0;
}

static int check_zones(void)
{
	struct device_node *sensor, *inactive, *cooler;
	struct thermal_zone_device *zones[8];
	struct thermal_cooling_device *cd;
	struct device *dev;
	int i, pass, count = 0, ret = -EINVAL;

	sensor = of_find_node_by_path("/houji-df-sensor");
	inactive = of_find_node_by_path("/houji-df-inactive");
	cooler = of_find_node_by_path("/houji-df-cooler");
	if (!sensor || !inactive || !cooler)
		goto put;
	dev = root_device_register("houji-df-sensor-test");
	if (IS_ERR(dev))
		goto put;
	gpu.state = KGSL_STATE_ACTIVE;
	kthread_init_work(&gpu.pwrctrl.cooling_work, kgsl_set_thermal_constraint);
	gpu.pwrctrl.cooling_worker = kthread_run_worker(0, "houji_df_thermal");
	if (IS_ERR(gpu.pwrctrl.cooling_worker)) {
		root_device_unregister(dev);
		goto put;
	}
	dev->of_node = sensor;
	for (i = 0; i < ARRAY_SIZE(zones); i++) {
		samples[i] = 25000;
		zones[i] = devm_thermal_of_zone_register(dev, i + 1, &samples[i], &sensor_ops);
		if (IS_ERR(zones[i]))
			goto unregister;
		count++;
	}
	for (pass = 0; pass < 2; pass++) {
		cd = thermal_of_cooling_device_register(pass ? cooler : inactive,
						       0, "houji-df-test", &gpu, &cooler_ops);
		if (IS_ERR(cd))
			goto unregister;
		for (i = 0; i < count; i++)
			if (check_binding(zones[i], cd, pass))
				break;
		if (pass && i == count && exercise_zones(zones, cd))
			i = 0;
		thermal_cooling_device_unregister(cd);
		if (i != count)
			goto unregister;
	}
	ret = 0;
unregister:
	while (count)
		devm_thermal_of_zone_unregister(dev, zones[--count]);
	kthread_destroy_worker(gpu.pwrctrl.cooling_worker);
	gpu.pwrctrl.cooling_worker = NULL;
	dev->of_node = NULL;
	root_device_unregister(dev);
put:
	of_node_put(cooler);
	of_node_put(inactive);
	of_node_put(sensor);
	if (!ret)
		pr_info("HOUJI_COOL PASS zones=8 inactive=0 active=8 trips=24\n");
	return ret;
}
