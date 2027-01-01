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
static int bit_set(const unsigned char *bits, unsigned int bit)
{
	return bits[bit / 8] & (1U << (bit % 8));
}

/* Query the actual evdev registration. Never consume or inject events. */
static void input_caps(int fd)
{
	static const struct { int axis, max; } ranges[] = {
		{ABS_MT_SLOT, 9},
		{ABS_MT_POSITION_X, 119999}, {ABS_MT_POSITION_Y, 266999},
		{ABS_MT_TOUCH_MAJOR, 255}, {ABS_MT_TOUCH_MINOR, 255},
		{ABS_MT_WIDTH_MAJOR, 255}, {ABS_MT_WIDTH_MINOR, 255},
	};
	unsigned char axes[(ABS_CNT + 7) / 8] = {0};
	unsigned char keys[(KEY_CNT + 7) / 8] = {0};
	unsigned char props[(INPUT_PROP_CNT + 7) / 8] = {0};
	struct input_id id;

	CHECK(!ioctl(fd, EVIOCGID, &id));
	CHECK(id.vendor == 0x06c2 && id.product == 0x0040);
	CHECK(ioctl(fd, EVIOCGPROP(sizeof(props)), props) > 0);
	CHECK(bit_set(props, INPUT_PROP_DIRECT));
	CHECK(ioctl(fd, EVIOCGBIT(EV_KEY, sizeof(keys)), keys) > 0);
	CHECK(bit_set(keys, BTN_TOUCH) && bit_set(keys, BTN_TOOL_FINGER));
	CHECK(bit_set(keys, KEY_WAKEUP) && bit_set(keys, KEY_GOTO));
	CHECK(ioctl(fd, EVIOCGBIT(EV_ABS, sizeof(axes)), axes) > 0);
	CHECK(bit_set(axes, ABS_MT_TRACKING_ID));
	for (size_t i = 0; i < sizeof(ranges) / sizeof(ranges[0]); i++) {
		struct input_absinfo a;

		CHECK(bit_set(axes, ranges[i].axis));
		CHECK(!ioctl(fd, EVIOCGABS(ranges[i].axis), &a));
		CHECK(a.minimum == 0 && a.maximum == ranges[i].max);
	}
}

static void check_nodes(int present)
{
	static const char *const paths[] = {
		TOUCH, KNOCK, "/proc/tp_fw_version", "/proc/tp_lockdown_info",
		"/sys/class/touch/touch_dev/abnormal_event",
		"/sys/class/touch/touch_dev/touch_finger_status",
		"/sys/class/touch/touch_dev/touch_thp_ic_cmd_data",
		"/sys/class/touch/touch_dev/palm_sensor",
	};
	int matches = 0;
	DIR *dir;

	for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]); i++)
		presence(paths[i], present);
	dir = opendir("/dev/input");
	if (!dir) {
		CHECK(!present && errno == ENOENT);
		return;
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
		if (!strcmp(name, "Xiaomi_Touch_Input_0")) {
			CHECK(present && ++matches == 1);
			input_caps(fd);
		}
		CHECK(!close(fd));
	}
	CHECK(!closedir(dir) && matches == present);
	if (present)
		dprintf(logfd, "<5>HOUJI-CAPS: evdev and service nodes OK\n");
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
	int touch, knock, watcher;
	unsigned char *page[5];
};

static void acquire(struct view *v, int mark)
{
	static const char enable[] = "enable_input_timeline1";
	unsigned char param[214];
	unsigned short geometry[4];
	int flags = PROT_READ | PROT_WRITE;

	check_nodes(1);
	check_status();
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
	presence(TOUCH, 0);
	module(PEER, 1);
	acquire(&first, 16);
	module(PEER, 0);
	disconnected(&first);
	presence(TOUCH, 0);
	presence(KNOCK, 0);
	stale(first.touch);
	stale(first.knock);
	module(PEER, 1);
	acquire(&second, 32);
	release_view(&first, 16);
	CHECK(!ioctl(second.touch, AREA, 1UL));
	module(PEER, 0);
	disconnected(&second);
	release_view(&second, 32);
	presence(TOUCH, 0);
	presence(KNOCK, 0);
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
	module("zsmalloc", 1);
	module("zram", 1);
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
		dprintf(logfd, "<5>HOUJI-VM: round %d complete\n", round);
#endif
		CHECK((taint() & ~(1UL << 12)) == (start & ~(1UL << 12)));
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
	dprintf(logfd, "<5>HOUJI-VM: PASS\n");
	reboot(RB_POWER_OFF);
	return 1;
}
