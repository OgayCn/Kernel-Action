/* SPDX-License-Identifier: GPL-2.0-only */
/* The sensor is always cool. No threshold crossing or real clock operation. */
#include <linux/thermal.h>

static int sensor_temp(struct thermal_zone_device *tz, int *temp)
{
	*temp = 25000;
	return 0;
}

static int zero_state(struct thermal_cooling_device *cd, unsigned long state)
{
	return state ? -EINVAL : 0;
}

static const struct thermal_zone_device_ops sensor_ops = {
	.get_temp = sensor_temp,
};
static const struct thermal_cooling_device_ops cooler_ops = {
	.get_max_state = kgsl_cooling_get_max_state,
	.get_cur_state = kgsl_cooling_get_cur_state,
	.set_cur_state = zero_state,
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
	dev->of_node = sensor;
	for (i = 0; i < ARRAY_SIZE(zones); i++) {
		zones[i] = devm_thermal_of_zone_register(dev, i + 1, NULL, &sensor_ops);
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
		thermal_cooling_device_unregister(cd);
		if (i != count)
			goto unregister;
	}
	ret = 0;
unregister:
	while (count)
		devm_thermal_of_zone_unregister(dev, zones[--count]);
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
