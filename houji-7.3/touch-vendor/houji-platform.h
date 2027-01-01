/* SPDX-License-Identifier: GPL-2.0-only */
/* One Houji touch core. Visible command interface is the final probe step. */
#ifndef HOUJI_TOUCH_PLATFORM_H
#define HOUJI_TOUCH_PLATFORM_H

static int houji_touch_start(void)
{
	int ret;

	ret = knock_node_init();
	if (ret)
		return ret;
	ret = xiaomi_touch_sys_init();
	if (ret)
		goto knock;
	ret = xiaomi_register_power_supply_event(&xiaomi_touch);
	if (ret)
		goto sysfs;
	ret = netlink_init();
	if (ret) {
		if (ret > 0)
			ret = -EIO;
		goto supply;
	}
	ret = xiaomi_touch_evdev_init(&xiaomi_touch);
	if (ret)
		goto net;
	ret = xiaomi_touch_operation_init(&xiaomi_touch);
	if (!ret)
		return 0;
	xiaomi_touch_evdev_remove();
net:
	netlink_exit();
supply:
	xiaomi_unregister_power_supply_event();
sysfs:
	xiaomi_touch_sys_remove();
knock:
	knock_node_release();
	return ret;
}

static void houji_touch_stop(void)
{
	xiaomi_touch_operation_remove();
	xiaomi_touch_evdev_remove();
	netlink_exit();
	xiaomi_unregister_power_supply_event();
	xiaomi_touch_sys_remove();
	knock_node_release();
}
#endif
