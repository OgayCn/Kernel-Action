/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef HOUJI_TOUCH_CORE_H
#define HOUJI_TOUCH_CORE_H

#ifndef HOUJI_CORE_TEST
#include <linux/device.h>
#include <linux/of.h>
#include <linux/of_platform.h>
#include <linux/platform_device.h>
#endif

/* The SDE follower endpoint is the DSI display, not its timing child. */
static bool houji_touch_panel_matches(struct device_node *node)
{
	struct device_node *timing;
	u64 id;
	bool match;

	if (!of_device_is_available(node))
		return false;
	if (of_device_is_compatible(node, "xiaomi,n3-42-0d-0a"))
		return true;
	if (!of_device_is_compatible(node, "qcom,dsi-display") ||
	    of_count_phandle_with_args(node, "qcom,dsi-default-panel", NULL) != 1)
		return false;
	timing = of_parse_phandle(node, "qcom,dsi-default-panel", 0);
	if (!timing)
		return false;
	match = of_device_is_available(timing) &&
		of_property_count_u32_elems(timing, "mi,panel-id") == 2 &&
		!of_property_read_u64(timing, "mi,panel-id", &id) &&
		id == 0x00004e3300420d00ULL;
	of_node_put(timing);
	return match;
}

/* Called by the platform child of the SPI transport, before any hardware I/O. */
static int houji_touch_core_link(struct device *consumer, struct device_node *spi)
{
	struct platform_device *core;
	struct device_node *node;
	struct device *supplier;
	int ret = 0;

	if (!consumer || !spi || !of_machine_is_compatible("xiaomi,houji"))
		return -ENODEV;
	if (of_count_phandle_with_args(spi, "xiaomi,touch-core", NULL) != 1 ||
	    of_count_phandle_with_args(spi, "panel", NULL) != 1)
		return -EINVAL;
	node = of_parse_phandle(spi, "panel", 0);
	if (!node)
		return -EINVAL;
	if (!houji_touch_panel_matches(node))
		ret = -ENODEV;
	of_node_put(node);
	if (ret)
		return ret;
	node = of_parse_phandle(spi, "xiaomi,touch-core", 0);
	if (!node)
		return -EINVAL;
	if (!of_device_is_available(node) ||
	    !of_device_is_compatible(node, "xiaomi,houji-touch-core")) {
		of_node_put(node);
		return -ENODEV;
	}
	core = of_find_device_by_node(node);
	of_node_put(node);
	if (!core)
		return -EPROBE_DEFER;
	supplier = &core->dev;
	if (supplier == consumer || supplier == consumer->parent) {
		put_device(supplier);
		return -EINVAL;
	}
	device_lock(supplier);
	if (!device_is_bound(supplier))
		ret = -EPROBE_DEFER;
	else if (!device_link_add(consumer, supplier, DL_FLAG_AUTOREMOVE_CONSUMER))
		ret = -EINVAL;
	device_unlock(supplier);
	put_device(supplier);
	return ret;
}

#endif
