// SPDX-License-Identifier: GPL-2.0-only
/* Disposable test peer. No SPI, firmware, input events or phone device nodes. */
#include <linux/input.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/of_platform.h>
#include <linux/power_supply.h>
#include "vm-follow.h"
#include "xiaomi_touch.h"

static struct platform_device *core;
static struct platform_device *peer;
static bool ready;
static int produced;

/* Only this throwaway peer publishes numbered markers. No controller,
 * protocol data, input events or changes to production driver entry points.
 */
static int burst(const char *val, const struct kernel_param *kp)
{
	unsigned int count;

	static_assert(sizeof(common_data_t) == 520);
	static_assert(offsetof(common_data_t, data_buf) == 8);
	if (!ready || kstrtouint(val, 10, &count) || !count || count > 24 || produced > 100)
		return -EINVAL;
	while (count--) {
		int values[] = { produced + 1, 73 };
		int *p = get_raw_data_base(0);

		if (!p)
			return -ENODEV;
		*p = ++produced;
		notify_raw_data_update(0);
		add_common_data_to_buf(0, SET_CUR_VALUE, DATA_MODE_27,
				       produced <= 10 ? 2 : 1, values);
	}
	return 0;
}

static const struct kernel_param_ops burst_ops = { .set = burst };
module_param_cb(burst, &burst_ops, NULL, 0200);

static int test_metadata(u8 value[8])
{
	memcpy(value, "VM-QUEUE", 8);
	return 0;
}

static int test_select(int value)
{
	return value ? -EIO : 0;
}

static int test_current(void)
{
	return 0;
}

static hardware_operation_t ops = {
	.ic_get_lockdown_info = test_metadata,
	.enable_touch_raw = test_select,
	.houji_selected_report = test_current,
};
static hardware_param_t shape = {
	.rx_num = 17, .tx_num = 38,
	.frame_data_page_size = 1, .frame_data_buf_size = 10,
	.raw_data_page_size = 5, .raw_data_buf_size = 5,
	.x_resolution = 1200, .y_resolution = 2670, .super_resolution_factor = 100,
};

static int __init guest_start(void)
{
	struct device_node *np;
	int ret;

	static_assert(sizeof(shape) == 214);
	static_assert(offsetof(hardware_param_t, lockdown_info) == 13);
	if (!of_machine_is_compatible("linux,dummy-virt") ||
	    of_machine_is_compatible("xiaomi,houji"))
		return -ENODEV;
	np = of_find_compatible_node(NULL, NULL, "test,houji-queue-only");
	if (!np)
		return -ENODEV;
	peer = of_find_device_by_node(np);
	of_node_put(np);
	if (!peer)
		return -ENODEV;
	ret = vm_follow_test(&peer->dev);
	if (ret)
		goto put;

	core = platform_device_register_simple("houji-touch-core", PLATFORM_DEVID_NONE, NULL, 0);
	if (IS_ERR(core)) {
		ret = PTR_ERR(core);
		goto put;
	}
	device_lock(&core->dev);
	ret = device_is_bound(&core->dev) ? 0 : -ENODEV;
	device_unlock(&core->dev);
	if (ret)
		goto unregister;
	if (!register_xiaomi_input_dev(0, shape.x_resolution * shape.super_resolution_factor - 1,
				       shape.y_resolution * shape.super_resolution_factor - 1, SYNA_PRI)) {
		ret = -ENODEV;
		goto unregister;
	}
	shape.super_resolution_factor = 0;
	ret = register_touch_panel(&peer->dev, 0, &shape, &ops);
	shape.super_resolution_factor = 100;
	if (ret != -EINVAL) {
		if (!ret)
			unregister_touch_panel(0);
		ret = -EPROTO;
		goto drop_input;
	}
	ret = register_touch_panel(&peer->dev, 0, &shape, &ops);
	if (!ret) {
		kernel_param_lock(THIS_MODULE);
		ready = true;
		kernel_param_unlock(THIS_MODULE);
		return 0;
	}
drop_input:
	unregister_xiaomi_input_dev(0);
unregister:
	platform_device_unregister(core);
put:
	put_device(&peer->dev);
	return ret;
}

static void __exit guest_stop(void)
{
	kernel_param_lock(THIS_MODULE);
	ready = false;
	kernel_param_unlock(THIS_MODULE);
	unregister_touch_panel(0);
	unregister_xiaomi_input_dev(0);
	platform_device_unregister(core);
	put_device(&peer->dev);
}

module_init(guest_start);
module_exit(guest_stop);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("QEMU virt only, synthetic queue lifecycle test");
