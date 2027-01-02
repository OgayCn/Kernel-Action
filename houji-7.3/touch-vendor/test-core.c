// SPDX-License-Identifier: GPL-2.0-only
/* Failure model for the two sides of the device link. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
typedef unsigned long long u64;
#define HOUJI_CORE_TEST
#define EPROBE_DEFER 517
#define DL_FLAG_AUTOREMOVE_CONSUMER 0x04
struct device_node { unsigned int id; };
struct device { struct device *parent; };
struct platform_device { struct device dev; };
static struct platform_device core;
static struct device consumer;
static struct device_node spi, panel = { 1 }, provider = { 2 };
static struct device_node timing = { 3 };
static int sde;
static unsigned int bad, links;
static int refs, nodes, locked;

static bool of_machine_is_compatible(const char *name)
{
	assert(!strcmp(name, "xiaomi,houji"));
	return bad != 1;
}
static int property(const char *key)
{
	if (!strcmp(key, "panel"))
		return 1;
	assert(!strcmp(key, "xiaomi,touch-core"));
	return 2;
}
static int of_count_phandle_with_args(struct device_node *n, const char *key, const char *unused)
{
	if (n == &panel) {
		assert(sde && !strcmp(key, "qcom,dsi-default-panel") && !unused);
		return sde == 2 ? 2 : 1;
	}
	assert(n == &spi && !unused);
	return bad == 1U + property(key) ? 2 : 1;
}
static struct device_node *of_parse_phandle(struct device_node *n, const char *key, int index)
{
	if (n == &panel) {
		assert(sde && !strcmp(key, "qcom,dsi-default-panel") && !index && nodes == 1);
		if (sde == 3)
			return NULL;
		nodes++;
		return &timing;
	}
	assert(n == &spi && index == 0);
	int i = property(key);
	if (bad == 3U + i)
		return NULL;
	nodes++;
	return i == 1 ? &panel : &provider;
}
static bool of_device_is_available(struct device_node *n)
{
	return n == &timing ? sde != 4 : bad != 5 + n->id;
}
static int of_property_count_u32_elems(struct device_node *n, const char *key)
{
	assert(n == &timing && !strcmp(key, "mi,panel-id"));
	return sde == 5 ? 1 : 2;
}
static int of_property_read_u64(struct device_node *n, const char *key, u64 *id)
{
	assert(n == &timing && !strcmp(key, "mi,panel-id"));
	*id = sde == 7 ? 0x420d00 : 0x4e3300420d00ULL;
	return sde == 6 ? -EINVAL : 0;
}
static bool of_device_is_compatible(struct device_node *n, const char *key)
{
	if (n == &panel && !strcmp(key, "qcom,dsi-display"))
		return sde != 0;
	if (n == &panel && sde)
		return false;
	assert(!strcmp(key, n == &panel ? "xiaomi,n3-42-0d-0a" : "xiaomi,houji-touch-core"));
	return bad != 7 + n->id;
}
static void of_node_put(struct device_node *n) { assert(n && nodes-- == (n == &timing ? 2 : 1)); }
static struct platform_device *of_find_device_by_node(struct device_node *n)
{
	assert(n == &provider && nodes == 1);
	if (bad == 10)
		return NULL;
	refs++;
	return &core;
}
static void device_lock(struct device *d) { assert(d == &core.dev && refs == 1 && !locked++); }
static void device_unlock(struct device *d) { assert(d == &core.dev && locked-- == 1); }
static void put_device(struct device *d) { assert(d == &core.dev && !locked && refs-- == 1); }
static bool device_is_bound(struct device *d)
{
	assert(d == &core.dev && locked == 1);
	return bad != 11;
}
static bool device_link_add(struct device *c, struct device *s, int flags)
{
	assert(c == &consumer && s == &core.dev && locked == 1 && flags == DL_FLAG_AUTOREMOVE_CONSUMER);
	if (bad == 12)
		return false;
	links++;
	return true;
}
#include "houji-core.h"

static int depth, fail, error;
static int xiaomi_touch;
static int start(int index)
{
	assert(depth + 1 == index);
	if (index == fail)
		return error;
	depth++;
	return 0;
}
static void stop(int index) { assert(depth-- == index); }
#define knock_node_init() start(1)
#define knock_node_release() stop(1)
#define xiaomi_touch_sys_init() start(2)
#define xiaomi_touch_sys_remove() stop(2)
#define xiaomi_register_power_supply_event(p) (assert((p) == &xiaomi_touch), start(3))
#define xiaomi_unregister_power_supply_event() stop(3)
#define netlink_init() start(4)
#define netlink_exit() stop(4)
#define xiaomi_touch_evdev_init(p) (assert((p) == &xiaomi_touch), start(5))
#define xiaomi_touch_evdev_remove() stop(5)
#define xiaomi_touch_operation_init(p) (assert((p) == &xiaomi_touch), start(6))
#define xiaomi_touch_operation_remove() stop(6)
#include "houji-platform.h"

int main(void)
{
	assert(houji_touch_core_link(NULL, &spi) == -ENODEV);
	assert(houji_touch_core_link(&consumer, NULL) == -ENODEV);
	assert(houji_touch_core_link(&core.dev, &spi) == -EINVAL);
	consumer.parent = &core.dev;
	assert(houji_touch_core_link(&consumer, &spi) == -EINVAL);
	consumer.parent = NULL;
	for (bad = 1; bad <= 12; bad++) {
		int ret = houji_touch_core_link(&consumer, &spi);
		assert(ret == ((bad == 10 || bad == 11) ? -EPROBE_DEFER :
			       (bad == 1 || (bad >= 6 && bad <= 9)) ? -ENODEV : -EINVAL));
		assert(!refs && !nodes && !locked && !links);
	}
	bad = 0;
	for (sde = 1; sde <= 7; sde++) {
		assert(houji_touch_core_link(&consumer, &spi) == (sde == 1 ? 0 : -ENODEV));
		assert(!refs && !nodes && !locked && links == (sde == 1));
		links = 0;
	}
	sde = 0;
	for (int i = 1; i <= 6; i++) {
		for (error = -517; error < 0; error++) {
			fail = i;
			assert(houji_touch_start() == error && !depth);
			fail = 0;
			assert(!houji_touch_start() && depth == 6);
			assert(!houji_touch_core_link(&consumer, &spi));
			assert(!refs && !nodes && !locked && links == 1);
			links = 0; /* driver core removes managed link on consumer unbind */
			houji_touch_stop();
			assert(!depth);
		}
	}
	fail = 4;
	error = 1;
	assert(houji_touch_start() == -EIO && !depth);
	puts("PASS supplier references, 3102 failed probes with rebind and positive transport error");
}
