// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#undef static_assert
#define static_assert(expr, ...) _Static_assert(expr, #expr)

typedef int8_t s8;
typedef int32_t s32;
typedef uint8_t u8;
typedef uint32_t u32;
#define MAX_TOUCH_PANEL_COUNT 2
#define MAX_TOUCH_ID 10
#define PAGE_SIZE 4096
#define BITS_PER_LONG (8 * sizeof(long))
#define BTN_TOUCH 0
#define BTN_TOOL_FINGER 1
#define IS_TOUCH_ID_INVALID(n) ((unsigned)(n) >= 2)
#define LOG_INFO(...) ((void)0)
#define LOG_ERROR(...) ((void)0)
#define cond_resched() ((void)0)
#define mutex_lock(m) ((void)0)
#define mutex_unlock(m) ((void)0)
#define input_mt_report_slot_state(d, k, v) ((void)0)
#define input_mt_slot(d, n) assert((unsigned)(n) < MAX_TOUCH_ID)
#define input_report_abs(d, k, v) ((void)0)
#define input_report_key(d, k, v) ((d)->keys[k] = (v))
#define input_sync(d) ((d)->syncs++)
#define __set_bit(n, p) (*(p) |= 1UL << (n))
#define __clear_bit(n, p) (*(p) &= ~(1UL << (n)))
#define report_stylus_event(id, p) NULL
static struct input_dev { int syncs, keys[2]; } panels[2], *input_devs[] = {panels, panels + 1};
static void *report_point_mmap_base;
#include "report.inc"

int main(void)
{
	hal_report_piont_t p[PAGE_SIZE / sizeof(hal_report_piont_t)] = {0};
	static_assert(sizeof(*p) == 56 && PAGE_SIZE / sizeof(*p) == 73, "report ABI");
	report_point_mmap_base = p;
	p[0].finger.prop[FINGER_SLOT] = 1;
	p[1].finger.prop[FINGER_SLOT] = MAX_TOUCH_ID;
	assert(!report_touch_event(0, 2));
	if (panels[0].syncs != 1) {
		puts("FAIL valid down lost sync after an invalid trailing slot");
		return 1;
	}
	assert(!report_touch_event(1, 1));
	p[0].finger.point_action = ACTION_UP;
	p[1].finger.prop[FINGER_SLOT] = -1;
	assert(!report_touch_event(0, 2));
	assert(panels[0].syncs == 2 && !panels[0].keys[0] && !panels[0].keys[1]);
	assert(panels[1].keys[0] && panels[1].keys[1]);
	p[0].finger.prop[FINGER_SLOT] = 0;
	assert(!report_touch_event(1, 1));
	assert(panels[1].keys[0] && panels[1].keys[1]);
	p[0].finger.prop[FINGER_SLOT] = 1;
	assert(!report_touch_event(1, 1));
	assert(!panels[1].keys[0] && !panels[1].keys[1]);
	assert(report_touch_event(0, 74) == -EINVAL);
	assert(!report_touch_event(0, 0) && panels[0].syncs == 2);
	assert(!report_touch_event(0, 73) && panels[0].syncs == 3);
	puts("PASS trailing slots, independent panel lifetimes, page limits and frame sync");
	return 0;
}
