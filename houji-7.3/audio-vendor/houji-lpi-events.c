// SPDX-License-Identifier: GPL-2.0-only
/* Houji Audio SSR client. The Google SM8650 pinctrl driver owns the pins and clocks. */
#include <linux/device.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/of_platform.h>
#include <linux/platform_device.h>
#include <linux/pm_runtime.h>
#include <soc/snd_event.h>

static int lpi_check_power(struct device *supplier, void *data)
{
	int ret;

	ret = pm_runtime_resume_and_get(supplier);
	if (ret < 0)
		return ret;
	pm_runtime_mark_last_busy(supplier);
	ret = pm_runtime_put_autosuspend(supplier);
	return ret < 0 ? ret : 0;
}

static const struct snd_event_ops lpi_events = {
	.enable = lpi_check_power,
};

static void lpi_detach(void *data)
{
	struct device *supplier = data;

	snd_event_client_deregister(supplier);
	put_device(supplier);
}

int msm_audio_attach_lpi(struct device *consumer, struct device_node *node)
{
	struct platform_device *pdev;
	struct device *supplier;
	int ret;

	if (!of_machine_is_compatible("xiaomi,houji") ||
	    !of_device_is_available(node) ||
	    !of_device_is_compatible(node, "qcom,sm8650-lpass-lpi-pinctrl") ||
	    of_device_is_compatible(node, "qcom,lpi-pinctrl"))
		return -EINVAL;
	pdev = of_find_device_by_node(node);
	if (!pdev)
		return -EPROBE_DEFER;
	supplier = &pdev->dev;
	device_lock(supplier);
	if (!device_is_bound(supplier) || !pm_runtime_enabled(supplier))
		ret = -EPROBE_DEFER;
	else if (!device_link_add(consumer, supplier, DL_FLAG_AUTOREMOVE_CONSUMER))
		ret = -EINVAL;
	else
		ret = 0;
	device_unlock(supplier);
	if (ret)
		goto put_supplier;

	ret = snd_event_client_register(supplier, &lpi_events, NULL);
	if (ret)
		goto put_supplier;
	ret = devm_add_action_or_reset(consumer, lpi_detach, supplier);
	if (ret)
		return ret;
	/* The event framework checks real runtime power on each group enable. */
	return snd_event_notify(supplier, SND_EVENT_UP);

put_supplier:
	put_device(supplier);
	return ret;
}
EXPORT_SYMBOL_GPL(msm_audio_attach_lpi);

MODULE_DESCRIPTION("Houji audio events for the SM8650 LPASS pin controller");
MODULE_LICENSE("GPL");
