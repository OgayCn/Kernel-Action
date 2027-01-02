/* SPDX-License-Identifier: GPL-2.0-only */
/* Synthetic HAL records on the disposable peer only. Read the real evdev queue. */
#define UPDATE_POINTS _IO('T', 6)
struct vm_point {
	int style, x, y, prop[10], action;
};
_Static_assert(sizeof(struct vm_point) == 56, "reference HAL point layout");

static int slot_value(int fd, int code, int slot)
{
	int a[11] = { code };

	CHECK(!ioctl(fd, EVIOCGMTSLOTS(sizeof(a)), a));
	return a[slot + 1];
}

static void check_packet(int fd, int active)
{
	struct pollfd p = { .fd = fd, .events = POLLIN };
	struct input_event ev[64];
	unsigned char keys[(KEY_CNT + 7) / 8] = {0};
	ssize_t n;
	int sync = 0;

	CHECK(poll(&p, 1, 1000) == 1 && p.revents == POLLIN);
	n = read(fd, ev, sizeof(ev));
	CHECK(n > 0 && !(n % sizeof(*ev)));
	for (size_t i = 0; i < (size_t)n / sizeof(*ev); i++) {
		if (ev[i].type == EV_SYN) {
			CHECK(ev[i].code == SYN_REPORT && i + 1 == (size_t)n / sizeof(*ev));
			sync++;
		}
	}
	CHECK(sync == 1 && !poll(&p, 1, 0));
	CHECK(ioctl(fd, EVIOCGKEY(sizeof(keys)), keys) > 0);
	CHECK(!!bit_set(keys, BTN_TOUCH) == active && !!bit_set(keys, BTN_TOOL_FINGER) == active);
}

static void point_test(struct view *v, int fd, int mark)
{
	struct vm_point *a = (void *)v->page[3];
	struct pollfd p = { .fd = fd, .events = POLLIN };
	int first, second;

	CHECK(!poll(&p, 1, 0));
	for (int i = 0; i < 10; i++)
		CHECK(slot_value(fd, ABS_MT_TRACKING_ID, i) == -1);
	CHECK(ioctl(v->touch, UPDATE_POINTS, 74UL) == -1 && errno == EINVAL);
	CHECK(ioctl(v->touch, UPDATE_POINTS, 256UL) == -1 && errno == EINVAL);
	CHECK(!ioctl(v->touch, UPDATE_POINTS, 0UL) && !poll(&p, 1, 0));
	a[0] = (struct vm_point){ .x = 12300 + mark, .y = 45000, .prop = {1, 9, 5} };
	a[1] = (struct vm_point){ .prop = {10} };
	CHECK(!ioctl(v->touch, UPDATE_POINTS, 2UL));
	check_packet(fd, 1);
	first = slot_value(fd, ABS_MT_TRACKING_ID, 1);
	CHECK(first >= 0 && slot_value(fd, ABS_MT_POSITION_X, 1) == 12300 + mark);
	CHECK(slot_value(fd, ABS_MT_POSITION_Y, 1) == 45000);
	CHECK(slot_value(fd, ABS_MT_TOUCH_MAJOR, 1) == 9 && slot_value(fd, ABS_MT_TOUCH_MINOR, 1) == 5);
	a[0].action = 1;
	a[0].x = 119999;
	a[0].y = 266999;
	a[1] = (struct vm_point){ .x = 718, .y = 256, .prop = {9, 8, 4} };
	CHECK(!ioctl(v->touch, UPDATE_POINTS, 2UL));
	check_packet(fd, 1);
	second = slot_value(fd, ABS_MT_TRACKING_ID, 9);
	CHECK(second >= 0 && second != first && slot_value(fd, ABS_MT_TRACKING_ID, 1) == first);
	CHECK(slot_value(fd, ABS_MT_POSITION_X, 1) == 119999 && slot_value(fd, ABS_MT_POSITION_Y, 1) == 266999);
	CHECK(slot_value(fd, ABS_MT_POSITION_X, 9) == 718 && slot_value(fd, ABS_MT_POSITION_Y, 9) == 256);
	a[0].action = 2;
	CHECK(!ioctl(v->touch, UPDATE_POINTS, 1UL));
	check_packet(fd, 1);
	CHECK(slot_value(fd, ABS_MT_TRACKING_ID, 1) == -1 && slot_value(fd, ABS_MT_TRACKING_ID, 9) == second);
	a[0] = a[1];
	a[0].action = 2;
	a[1].prop[0] = -1;
	CHECK(!ioctl(v->touch, UPDATE_POINTS, 2UL));
	check_packet(fd, 0);
	CHECK(slot_value(fd, ABS_MT_TRACKING_ID, 9) == -1);
	CHECK(!close(fd));
	point_checks++;
}
