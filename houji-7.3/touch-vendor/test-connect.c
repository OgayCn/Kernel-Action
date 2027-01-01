// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#define MODE_APPLICATION_FIRMWARE 1
#define REPORT_THP 0xc0
#define REPORT_TOUCH 0x11
#define READ_ONCE(v) (v)
#define WRITE_ONCE(v, set) ((v) = (set))
#define LOGE(...) (logs++)
struct syna_tcm { void *tcm_dev; bool enable_touch_raw, houji_route_confirmed; };
static struct syna_tcm controller;
static int events, requests, logs, fail, error;
static bool input, irq, panel;
static int report[4];
static int syna_tcm_enable_report(void *dev, int code, bool on)
{
	assert(dev == &controller && requests < 3);
	report[requests++] = on ? code : -code;
	if (events && requests <= 2)
		return events == 2 && requests == 1 ? 0 : -EIO;
	return (requests == 3 && fail) ? -EIO : 0;
}
#include "houji-report.h"

static int syna_dev_set_up_app_fw(struct syna_tcm *t)
{
	assert(t == &controller && !input && !irq && !panel);
	return fail == 1 ? error : 0;
}
static int syna_dev_set_up_input_device(struct syna_tcm *t)
{
	assert(t == &controller && !input && !irq && !panel);
	if (fail == 2)
		return error;
	input = true;
	return 0;
}
static int syna_dev_request_irq(struct syna_tcm *t)
{
	assert(t == &controller && input && !irq && !panel);
	if (fail == 3)
		return error;
	irq = true;
	return 0;
}
static int syna_xiaomi_touch_probe(struct syna_tcm *t)
{
	assert(t == &controller && input && irq && !panel);
	if (fail == 4)
		return error;
	panel = true;
	return 0;
}
static int syna_tcm_enable_touch_raw(int en)
{
	assert(input && irq && panel && !en);
	return fail == 5 ? error : 0;
}
static void syna_dev_release_irq(struct syna_tcm *t)
{
	assert(t == &controller && input && irq);
	irq = false;
}
static void syna_xiaomi_touch_remove(struct syna_tcm *t)
{
	assert(t == &controller && input && irq && panel);
	panel = false;
	syna_dev_release_irq(t);
}
static void syna_dev_release_input_device(struct syna_tcm *t)
{
	assert(t == &controller && input && !irq && !panel);
	input = false;
}
#include "houji-connect.h"

int main(void)
{
	controller.tcm_dev = &controller;
	for (int mode = 0; mode < 256; mode++)
		if (mode != MODE_APPLICATION_FIRMWARE)
			assert(houji_touch_connect(&controller, mode) == -ENODEV);
	for (error = -517; error < 0; error++)
		for (fail = 1; fail <= 5; fail++) {
			assert(houji_touch_connect(&controller, 1) == error);
			assert(!input && !irq && !panel);
		}
	assert(!houji_touch_connect(&controller, 1));
	assert(input && irq && panel);
	syna_xiaomi_touch_remove(&controller);
	syna_dev_release_input_device(&controller);
	for (int prior = 0; prior <= 1; prior++)
		for (int next = 0; next <= 1; next++)
			for (events = 0; events <= 2; events++)
				for (fail = 0; fail <= 1; fail++) {
					controller.enable_touch_raw = prior;
					controller.houji_route_confirmed = true;
					logs = requests = 0;
					int restore = events == 2 && prior != next;
					assert(houji_report_select(&controller, next) == (events ? -EIO : 0));
					assert(controller.enable_touch_raw == (events ? prior : next));
					assert(controller.houji_route_confirmed == !events);
					assert(requests == (events == 1 ? 1 : 2 + restore));
					assert(report[0] == -(next ? REPORT_TOUCH : REPORT_THP));
					if (requests >= 2)
						assert(report[1] == (next ? REPORT_THP : REPORT_TOUCH));
					if (restore)
						assert(report[2] == (prior ? REPORT_THP : REPORT_TOUCH));
					assert(logs == (restore && fail));
				}
	puts("PASS 255 non-app modes, 2585 probe failures and 24 report routing cases");
}
