/* SPDX-License-Identifier: GPL-2.0-only */
/* Called only on the synthetic virt platform. Exercise the real DRM registry,
 * fwnode reference, workqueue, and the header used by the SPI client.
 */
#include <drm/drm_connector.h>
#include "houji-panel.h"

struct vm_display {
	struct drm_panel panel;
};

static const struct drm_panel_funcs vm_ops = { };
static unsigned int vm_transitions, vm_values;

static void vm_set_awake(bool awake)
{
	vm_transitions++;
	vm_values = (vm_values << 1) | awake;
}

static int vm_follow(struct device *source, struct device *consumer)
{
	/* One invocation per module load. Work items outlive the callback stack. */
	static struct houji_panel_link link, second;
	struct vm_display *d;
	struct drm_panel *p;
	void *group;
	int ret = -EPROTO;

	vm_transitions = vm_values = 0;
	if (houji_panel_attach(&link, consumer, vm_set_awake) != -EPROBE_DEFER) {
		houji_panel_detach(&link);
		return -EPROTO;
	}

	group = devres_open_group(source, NULL, GFP_KERNEL);
	if (!group)
		return -ENOMEM;
	d = devm_drm_panel_alloc(source, struct vm_display, panel, &vm_ops,
				 DRM_MODE_CONNECTOR_DSI);
	devres_close_group(source, group);
	if (IS_ERR(d)) {
		devres_release_group(source, group);
		return PTR_ERR(d);
	}
	p = &d->panel;
	drm_panel_add(p);

	/* A consumer attached before the first successful enable. */
	if (houji_panel_attach(&link, consumer, vm_set_awake))
		goto remove;
	houji_panel_start(&link);
	drm_panel_prepare(p);
	flush_work(&link.update);
	if (vm_transitions)
		goto remove;
	drm_panel_enable(p);
	flush_work(&link.update);
	if (vm_transitions != 1 || vm_values != 1)
		goto remove;
	drm_panel_disable(p);
	drm_panel_unprepare(p);
	flush_work(&link.update);
	if (vm_transitions != 2 || vm_values != 2)
		goto remove;
	drm_panel_prepare(p);
	drm_panel_enable(p);
	flush_work(&link.update);
	houji_panel_detach(&link);
	if (vm_transitions != 3 || vm_values != 5)
		goto remove;

	/* The already-on notification must wait until probe commits. */
	if (houji_panel_attach(&link, consumer, vm_set_awake))
		goto remove;
	flush_work(&link.update);
	if (vm_transitions != 3 || !link.changed || !link.awake)
		goto remove;
	houji_panel_start(&link);
	flush_work(&link.update);
	if (vm_transitions != 4 || vm_values != 11)
		goto remove;
	ret = 0;
remove:
	drm_panel_remove(p);
	if (p->enabled)
		drm_panel_disable(p);
	if (p->prepared)
		drm_panel_unprepare(p);
	if (!ret) {
		flush_work(&link.update);
		if (vm_transitions != 5 || vm_values != 22 ||
		    houji_panel_attach(&second, consumer, vm_set_awake) != -EPROBE_DEFER)
			ret = -EPROTO;
	}
	houji_panel_detach(&second);
	/* With the display gone the last consumer still holds a panel ref. */
	devres_release_group(source, group);
	houji_panel_detach(&link);
	if (!ret)
		pr_info("HOUJI-FOLLOW: defer on off on reattach off released\n");
	return ret;
}

static int vm_follow_test(struct device *consumer)
{
	struct platform_device *display;
	struct device_node *node;
	int ret;

	node = of_parse_phandle(consumer->of_node, "panel", 0);
	if (!node || !of_device_is_compatible(node, "test,houji-virtual-panel")) {
		of_node_put(node);
		return -EINVAL;
	}
	display = of_find_device_by_node(node);
	of_node_put(node);
	if (!display)
		return -ENODEV;
	ret = vm_follow(&display->dev, consumer);
	put_device(&display->dev);
	return ret;
}
