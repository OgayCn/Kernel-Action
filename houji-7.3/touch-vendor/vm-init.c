// SPDX-License-Identifier: GPL-2.0-only
/* Disposable QEMU PID 1. No user data or hardware. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

static int logfd = -1;
static _Noreturn void fail(const char *op, int line)
{
	int e = errno;
	dprintf(logfd < 0 ? 2 : logfd, "<3>HOUJI-VM: FAIL line=%d %s errno=%d\n", line, op, e);
	reboot(RB_POWER_OFF);
	_exit(1);
}

#define CHECK(x) do { if (!(x)) fail(#x, __LINE__); } while (0)
#define PEER "houji_vm_panel"
#define CORE "xiaomi_touch"
#define TCM "synaptics_tcm2"
#define TOUCH "/dev/xiaomi-touch"
#define KNOCK "/dev/xiaomi-touch-knock"
#define AREA _IO('T', 2)
#define SELECT _IO('T', 3)

static unsigned long taint(void)
{
	FILE *f = fopen("/proc/sys/kernel/tainted", "r");
	unsigned long value;

	CHECK(f && fscanf(f, "%lu", &value) == 1);
	fclose(f);
	return value;
}

static void presence(const char *path, int wanted)
{
	int ret = access(path, F_OK);
	if (wanted ? ret != 0 : (ret != -1 || errno != ENOENT))
		fail(path, __LINE__);
}

static void module(const char *name, int load)
{
	char path[128];

	if (load) {
		snprintf(path, sizeof(path), "/modules/%.63s.ko", name);
		int fd = open(path, O_RDONLY | O_CLOEXEC);

		CHECK(fd >= 0);
		if (syscall(SYS_finit_module, fd, "", 0))
			fail(name, __LINE__);
		CHECK(!close(fd));
	} else if (syscall(SYS_delete_module, name, O_NONBLOCK)) {
		fail(name, __LINE__);
	}
	snprintf(path, sizeof(path), "/sys/module/%.63s", name);
	presence(path, load);
}

#ifndef GUEST_LOADER_TEST
#define ATTR_ROOT "/sys/class/touch/touch_dev"
static unsigned int bound_checks, removal_checks, group_checks;
static unsigned int queue_checks, point_checks;

/* Keep successful runs under the default /dev/kmsg burst limit. */
static void report_checks(int round)
{
#ifdef HOUJI_COMBINED
	const unsigned int expected = 3;
#else
	const unsigned int expected = 2;
#endif

	CHECK(bound_checks == expected && removal_checks == expected);
	CHECK(group_checks == expected && queue_checks == expected);
	CHECK(point_checks == expected);
	CHECK(dprintf(logfd, "<5>HOUJI-CAPS: round %d verified %u bindings %u removals %u groups of 21 %u ring tests %u point tests\n",
		      round, bound_checks, removal_checks, group_checks, queue_checks, point_checks) > 0);
	point_checks = 0;
	bound_checks = removal_checks = group_checks = queue_checks = 0;
}

static int bit_set(const unsigned char *bits, unsigned int bit)
{
	return bits[bit / 8] & (1U << (bit % 8));
}

/* Repeat the static sysfs query used on the working N3. No event data. */
static void input_field(const char *event, const char *field, const char *expected)
{
	char path[384], buf[64];
	int n = snprintf(path, sizeof(path), "/sys/class/input/%s/device/%s", event, field);
	CHECK(n > 0 && (size_t)n < sizeof(path));
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	CHECK(fd >= 0);
	ssize_t size = read(fd, buf, sizeof(buf));
	CHECK(!close(fd));
	if (size != (ssize_t)strlen(expected) || memcmp(buf, expected, strlen(expected)))
		fail(field, __LINE__);
}

/* Independently check ioctl results, including the ranges not exposed in sysfs. */
static void input_caps(int fd, const char *event)
{
	static const struct { int axis, max; } ranges[] = {
		{ABS_X, 119999}, {ABS_Y, 266999},
		{ABS_MT_SLOT, 9},
		{ABS_MT_POSITION_X, 119999}, {ABS_MT_POSITION_Y, 266999},
		{ABS_MT_TOUCH_MAJOR, 255}, {ABS_MT_TOUCH_MINOR, 255},
	};
	unsigned char axes[(ABS_CNT + 7) / 8] = {0};
	unsigned char keys[(KEY_CNT + 7) / 8] = {0};
	unsigned char props[(INPUT_PROP_CNT + 7) / 8] = {0};
	unsigned long long mask = 0;
	struct input_id id;

	input_field(event, "name", "synaptics_tcm_touch\n");
	input_field(event, "id/vendor", "0000\n");
	input_field(event, "id/product", "0001\n");
	input_field(event, "properties", "2\n");
	input_field(event, "capabilities/abs", "263800000000003\n");
	CHECK(!ioctl(fd, EVIOCGID, &id));
	CHECK(id.vendor == 0 && id.product == 1);
	CHECK(ioctl(fd, EVIOCGPROP(sizeof(props)), props) > 0);
	CHECK(bit_set(props, INPUT_PROP_DIRECT));
	CHECK(ioctl(fd, EVIOCGBIT(EV_KEY, sizeof(keys)), keys) > 0);
	CHECK(bit_set(keys, BTN_TOUCH) && bit_set(keys, BTN_TOOL_FINGER));
	CHECK(bit_set(keys, KEY_WAKEUP) && bit_set(keys, KEY_GOTO));
	CHECK(ioctl(fd, EVIOCGBIT(EV_ABS, sizeof(axes)), axes) > 0);
	_Static_assert(ABS_CNT == 64, "expected 64 axis codes");
	for (int i = 0; i < ABS_CNT; i++)
		if (bit_set(axes, i))
			mask |= 1ULL << i;
	CHECK(mask == 0x0263800000000003ULL);
	CHECK(bit_set(axes, ABS_MT_TRACKING_ID));
	for (size_t i = 0; i < sizeof(ranges) / sizeof(ranges[0]); i++) {
		struct input_absinfo a;

		CHECK(bit_set(axes, ranges[i].axis));
		CHECK(!ioctl(fd, EVIOCGABS(ranges[i].axis), &a));
		CHECK(a.minimum == 0 && a.maximum == ranges[i].max);
	}
}

static void check_attributes(int present)
{
	/* First 16 match the stock N3 attribute group. The public source adds five.
	 * Check metadata before Android init could change modes. Do not invoke callbacks.
	 */
	static const char *const names[] = {
		"fod_press_status", "fod_test", "panel_vendor", "panel_color",
		"panel_display", "touch_vendor", "touch_doze_analysis", "touch_ic_buffer",
		"resolution_factor", "abnormal_event", "enable_touch_raw", "palm_sensor",
		"touch_thp_ic_cmd_data", "touch_thp_ic_cmd", "touch_finger_status", "touch_log_level",
		"fod_longpress_gesture_enabled", "gesture_single_tap_enabled", "gesture_single_tap_state",
		"gesture_double_tap_enabled", "gesture_double_tap_state",
	};
	struct stat st;
	int dir;

	_Static_assert(sizeof(names) / sizeof(names[0]) == 21, "unexpected touch ABI");
	if (!present) {
		CHECK(lstat(ATTR_ROOT, &st) == -1 && errno == ENOENT);
		CHECK(lstat("/sys/class/touch", &st) == -1 && errno == ENOENT);
		return;
	}
	dir = open(ATTR_ROOT, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
	CHECK(dir >= 0);
	for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
		for (size_t j = 0; j < i; j++)
			CHECK(strcmp(names[i], names[j]));
		if (fstatat(dir, names[i], &st, AT_SYMLINK_NOFOLLOW) ||
		    !S_ISREG(st.st_mode) || (st.st_mode & 07777) != 0664)
			fail(names[i], __LINE__);
	}
	CHECK(!close(dir));
	group_checks++;
}

static int check_nodes(int present)
{
	static const char *const paths[] = {
		TOUCH, KNOCK, "/proc/tp_fw_version", "/proc/tp_lockdown_info",
	};
	int matches = 0, evdev = -1;
	DIR *dir;

	check_attributes(present);
	for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]); i++)
		presence(paths[i], present);
	dir = opendir("/dev/input");
	if (!dir) {
		CHECK(!present && errno == ENOENT);
		return -1;
	}
	for (;;) {
		char name[128] = {0};
		struct dirent *item;
		int fd;

		errno = 0;
		item = readdir(dir);
		if (!item) {
			CHECK(errno == 0);
			break;
		}
		if (strncmp(item->d_name, "event", 5))
			continue;
		fd = openat(dirfd(dir), item->d_name, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
		CHECK(fd >= 0);
		CHECK(ioctl(fd, EVIOCGNAME(sizeof(name)), name) > 0);
		CHECK(strcmp(name, "Xiaomi_Touch_Input_0"));
		if (!strcmp(name, "synaptics_tcm_touch")) {
			CHECK(present && ++matches == 1);
			input_caps(fd, item->d_name);
			evdev = fd;
			continue;
		}
		CHECK(!close(fd));
	}
	CHECK(!closedir(dir) && matches == present);
	if (present)
		bound_checks++;
	return evdev;
}

static const size_t sizes[] = {10, 25, 45, 1, 1};
static void check_status(void)
{
	char text[4] = {0};
	int fd = open("/sys/class/touch/touch_dev/resolution_factor", O_RDONLY);

	CHECK(fd >= 0);
	CHECK(read(fd, text, sizeof(text)) == 3 && !memcmp(text, "100", 3));
	CHECK(!close(fd));
	fd = open("/sys/class/touch/touch_dev/enable_touch_raw", O_RDWR);
	CHECK(fd >= 0);
	CHECK(read(fd, text, sizeof(text)) == 2 && !memcmp(text, "0\n", 2));
	CHECK(!lseek(fd, 0, SEEK_SET) && write(fd, "1", 1) == -1 && errno == EIO);
	CHECK(!lseek(fd, 0, SEEK_SET) && read(fd, text, sizeof(text)) == 2);
	CHECK(!memcmp(text, "0\n", 2));
	CHECK(!lseek(fd, 0, SEEK_SET) && write(fd, "0", 1) == 1);
	CHECK(!close(fd));
}

struct view {
	int touch, knock, watcher, resolution;
	unsigned char *page[5];
};

#include "vm-points.h"
#include "vm-read-frame.h"

#define FRAME_INDEX _IO('T', 4)
#define NEXT_RAW _IOR('T', 5, int)
#define PUBLISH_RAW _IOW('T', 5, int)
#define ALL_QUEUES (POLLPRI | POLLRDNORM | POLLRDBAND)

struct command {
	unsigned char id, cmd;
	unsigned short mode, len;
	int values[128];
};

static void queue_mask(int fd, int mask)
{
	struct pollfd p = {.fd = fd, .events = ALL_QUEUES};

	CHECK(poll(&p, 1, 0) == !!mask && p.revents == mask);
}

static void drain(struct view *v, int fd, int end, int pending, int64_t begin, int64_t finish)
{
	struct command msg;
	int count = pending > 10 ? 10 : pending;

	queue_mask(fd, ALL_QUEUES);
	for (int i = end - count; i < end; i++) {
		int slot = ioctl(fd, FRAME_INDEX, 0UL);

		CHECK(slot == i % 10);
		begin = check_frame(v->page[0] + slot * 4096, i, begin, finish);
	}
	CHECK(ioctl(fd, FRAME_INDEX, 0UL) == -1 && errno == EPERM);
	queue_mask(fd, POLLRDNORM | POLLRDBAND);
	for (int i = end - count; i < end; i++) {
		CHECK(read(fd, &msg, sizeof(msg)) == (ssize_t)sizeof(msg));
		CHECK(!msg.id && !msg.cmd && msg.mode == 27 && msg.len == (i < 10 ? 2 : 1));
		CHECK(msg.values[0] == i + 1 && msg.values[1] == (i < 10 ? 73 : 0));
	}
	CHECK(!read(fd, &msg, sizeof(msg)));
	queue_mask(fd, POLLRDBAND);
	count = pending > 5 ? 5 : pending;
	for (int i = end - count; i < end; i++) {
		int slot = ioctl(fd, NEXT_RAW, 0UL);
		int value;

		CHECK(slot == i % 5);
		memcpy(&value, v->page[1] + slot * 5 * 4096, sizeof(value));
		CHECK(value == i + 1);
	}
	CHECK(ioctl(fd, NEXT_RAW, 0UL) == -1 && errno == EPERM);
	queue_mask(fd, 0);
}

static void queue_test(struct view *v)
{
	const int bursts[] = {10, 23, 1};
	int readers[] = {v->touch, open(TOUCH, O_RDWR | O_CLOEXEC)};
	int end = 0;

	CHECK(readers[1] >= 0 && !ioctl(readers[1], SELECT, 0UL));
	for (int i = 0; i < 2; i++) {
		struct command msg;
		int n = 0;

		while (read(readers[i], &msg, sizeof(msg)) == (ssize_t)sizeof(msg))
			CHECK(++n <= 10);
		queue_mask(readers[i], 0);
	}
	for (int j = 0; j < 3; j++) {
		char text[16];
		int fd = open("/sys/module/" PEER "/parameters/burst", O_WRONLY | O_CLOEXEC);
		int len = snprintf(text, sizeof(text), "%d", bursts[j]);
		int64_t begin = wall_ns(), finish;

		CHECK(fd >= 0 && write(fd, text, len) == len && !close(fd));
		finish = wall_ns();
		for (int i = 0; i < bursts[j]; i++) {
			int value = end + 1;

			memcpy(v->page[1] + (end % 5) * 5 * 4096, &value, sizeof(value));
			CHECK(!ioctl(v->touch, PUBLISH_RAW, 0UL));
			end++;
		}
		drain(v, readers[0], end, bursts[j], begin, finish);
		queue_mask(readers[1], ALL_QUEUES);
		/* Hold the second reader over the first two bursts. */
		if (j)
			drain(v, readers[1], end, j == 1 ? end : bursts[j], begin, finish);
	}
	CHECK(!close(readers[1]));
	queue_checks++;
}

static void acquire(struct view *v, int mark)
{
	static const char enable[] = "enable_input_timeline1";
	unsigned char param[214];
	unsigned short geometry[4];
	int flags = PROT_READ | PROT_WRITE;

	int evdev = check_nodes(1);

	CHECK(evdev >= 0);
	check_status();
	/* Leave this descriptor unread so seq_file has no cached bytes. */
	v->resolution = open(ATTR_ROOT "/resolution_factor", O_RDONLY | O_CLOEXEC);
	CHECK(v->resolution >= 0);
	v->touch = open(TOUCH, O_RDWR);
	v->knock = open(KNOCK, O_RDWR);
	CHECK(v->touch >= 0 && v->knock >= 0);
	CHECK(!ioctl(v->touch, SELECT, 0UL));
	CHECK(!ioctl(v->touch, _IOR('T', 1, unsigned char[214]), param));
	memcpy(geometry, param, sizeof(geometry));
	CHECK(geometry[0] == 1200 && geometry[1] == 2670);
	CHECK(geometry[2] == 17 && geometry[3] == 38 && param[8] == 100);
	CHECK(param[9] == 1 && param[10] == 10 && param[11] == 5 && param[12] == 5);
	CHECK(!memcmp(param + 13, "VM-QUEUE", 8));
	CHECK(write(v->touch, enable, sizeof(enable)-1) == (ssize_t)sizeof(enable)-1);
	for (int i = 0; i < 5; i++) {
		int fd = i == 4 ? v->knock : v->touch;
		size_t len = sizes[i] * 4096;

		if (i != 4)
			CHECK(!ioctl(fd, AREA, (unsigned long)i + 1));
		v->page[i] = mmap(NULL, len, flags, MAP_SHARED, fd, 0);
		CHECK(v->page[i] != MAP_FAILED);
		CHECK(!v->page[i][len-1]);
		v->page[i][len-1] = mark + i;
		unsigned char *tail = mmap(NULL, 4096, PROT_READ, MAP_SHARED, fd, len - 4096);
		CHECK(tail != MAP_FAILED && tail[4095] == mark + i);
		CHECK(!munmap(tail, 4096));
	}
	point_test(v, evdev, mark);
	queue_test(v);
	v->watcher = epoll_create1(EPOLL_CLOEXEC);
	CHECK(v->watcher >= 0);
	struct epoll_event interest = {.events = EPOLLPRI | EPOLLONESHOT, .data.u32 = 1};
	CHECK(!epoll_ctl(v->watcher, EPOLL_CTL_ADD, v->touch, &interest));
	interest.events = EPOLLIN | EPOLLONESHOT;
	interest.data.u32 = 2;
	CHECK(!epoll_ctl(v->watcher, EPOLL_CTL_ADD, v->knock, &interest));
	CHECK(!epoll_wait(v->watcher, &interest, 1, 0));
}

static void disconnected(struct view *v)
{
	unsigned int seen = 0;

	check_nodes(0);
	for (int i = 0; i < 2; i++) {
		struct epoll_event event;

		CHECK(epoll_wait(v->watcher, &event, 1, 1000) == 1);
		CHECK((event.events & (EPOLLERR | EPOLLHUP)) == (EPOLLERR | EPOLLHUP));
		seen |= event.data.u32;
	}
	CHECK(seen == 3);
	CHECK(!close(v->watcher));
	removal_checks++;
}

static void stale(int fd)
{
	struct pollfd p = {.fd = fd, .events = POLLIN | POLLPRI};
	CHECK(poll(&p, 1, 0) == 1);
	CHECK((p.revents & (POLLERR | POLLHUP)) == (POLLERR | POLLHUP));
	CHECK(ioctl(fd, AREA, 1UL) == -1 && errno == ENODEV);
}

static void release_view(struct view *v, int mark)
{
	char c;

	/* For the first view the same pathname already belongs to the new peer. */
	CHECK(read(v->resolution, &c, 1) == -1 && errno == ENODEV);
	CHECK(!close(v->resolution));
	stale(v->touch);
	stale(v->knock);
	CHECK(!close(v->touch) && !close(v->knock));
	for (int i = 0; i < 5; i++) {
		size_t len = sizes[i] * 4096;

		CHECK(v->page[i][len-1] == mark + i);
		CHECK(!munmap(v->page[i], len));
	}
}

static void exercise(void)
{
	struct view first, second;

	presence("/sys/bus/platform/drivers/houji-touch-core", 1);
	presence("/sys/bus/platform/drivers/houji-tcm-child", 1);
	presence("/sys/bus/spi/drivers/houji-n3-tcm", 1);
	check_nodes(0);
	module(PEER, 1);
	acquire(&first, 16);
	module(PEER, 0);
	disconnected(&first);
	stale(first.touch);
	stale(first.knock);
	module(PEER, 1);
	acquire(&second, 32);
	release_view(&first, 16);
	CHECK(!ioctl(second.touch, AREA, 1UL));
	module(PEER, 0);
	disconnected(&second);
	release_view(&second, 32);
}
#endif

#ifdef HOUJI_COMBINED
#include "../vendor-integration/coexist.h"
#endif

int main(void)
{
	if (getpid() != 1)
		return 2;
	CHECK(!mount("proc", "/proc", "proc", 0, NULL));
	CHECK(!mount("sysfs", "/sys", "sysfs", 0, NULL));
	logfd = open("/dev/kmsg", O_WRONLY);
	CHECK(logfd >= 0 && sysconf(_SC_PAGESIZE) == 4096);
	presence("/sys/firmware/devicetree/base/houji-queue-only", 1);
	CHECK(!mount("devtmpfs", "/dev", "devtmpfs", 0, NULL));
	unsigned long start = taint();
#ifdef HOUJI_COMBINED
	android_lookup("automatic");
	module("zram", 0);
	module("zsmalloc", 0);
	android_lookup("explicit");
	module("fastrpc", 1);
	base_ready();
#endif
	for (int round = 1; round <= 2; round++) {
#ifdef GUEST_LOADER_TEST
		module("qcom_common", 1);
		module("qcom_common", 0);
		dprintf(logfd, "<5>HOUJI-VM: preflight %d\n", round);
#elif defined(HOUJI_COMBINED)
		coexist(round);
#else
		module(CORE, 1);
		module(TCM, 1);
		exercise();
		module(TCM, 0);
		module(CORE, 0);
		presence("/sys/bus/spi/drivers/houji-n3-tcm", 0);
		presence("/sys/bus/platform/drivers/houji-touch-core", 0);
#endif
		CHECK((taint() & ~(1UL << 12)) == (start & ~(1UL << 12)));
#ifndef GUEST_LOADER_TEST
		report_checks(round);
		CHECK(dprintf(logfd, "<5>HOUJI-VM: round %d complete\n", round) > 0);
#endif
	}
#ifdef HOUJI_COMBINED
	base_ready();
	module("fastrpc", 0);
	module("zram", 0);
	module("zsmalloc", 0);
	presence("/sys/block/zram0", 0);
	presence("/sys/bus/rpmsg/drivers/qcom,fastrpc", 0);
	CHECK((taint() & ~(1UL << 12)) == (start & ~(1UL << 12)));
#endif
	CHECK(dprintf(logfd, "<5>HOUJI-VM: PASS\n") > 0);
	reboot(RB_POWER_OFF);
	return 1;
}
