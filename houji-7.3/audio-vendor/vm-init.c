// SPDX-License-Identifier: GPL-2.0-only
/* PID 1 for a disposable QEMU virt guest with no disks, NICs or phone devices. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/syscall.h>
#include <unistd.h>

static int logfd = -1;
static char names[64][64];

static _Noreturn void fail(const char *what, const char *name)
{
	int err = errno;

	dprintf(logfd < 0 ? 2 : logfd, "<3>HOUJI-VM: FAIL %s %s errno=%d\n", what, name, err);
	reboot(RB_POWER_OFF);
	_exit(1);
}

static void expect_path(const char *path, int present)
{
	if (access(path, F_OK) == 0) {
		if (!present)
			fail("unexpected", path);
	} else if (present || errno != ENOENT) {
		fail("missing or inaccessible", path);
	}
}

static unsigned long taint(void)
{
	FILE *f = fopen("/proc/sys/kernel/tainted", "r");
	unsigned long value;

	if (!f || fscanf(f, "%lu", &value) != 1)
		fail("read", "taint");
	fclose(f);
	return value;
}

#ifndef GUEST_LOADER_TEST
static void check_card(void)
{
	const char *path = "/sys/kernel/snd_card/card_state";
	char value[8] = {0};
	int fd = open(path, O_RDWR);

	if (fd < 0 || read(fd, value, sizeof(value)) != 1 || value[0] != '0')
		fail("offline", path);
	if (lseek(fd, 0, SEEK_SET) || write(fd, "1", 1) != -1 || errno != EAGAIN)
		fail("premature online", path);
	if (lseek(fd, 0, SEEK_SET) || read(fd, value, sizeof(value)) != 1 || value[0] != '0')
		fail("changed state", path);
	close(fd);
}
#endif

int main(void)
{
	if (getpid() != 1)
		return 2;
	if (mount("proc", "/proc", "proc", 0, NULL) ||
	    mount("sysfs", "/sys", "sysfs", 0, NULL))
		fail("mount", "proc/sys");
	logfd = open("/dev/kmsg", O_WRONLY);
	if (logfd < 0)
		fail("open", "kmsg");
	expect_path("/sys/firmware/devicetree/base", 1);
	expect_path("/sys/bus/soundwire", 1);
	expect_path("/sys/bus/houji-swr", 0);
	expect_path("/sys/kernel/snd_card", 0);
	unsigned long start = taint();
	FILE *f = fopen("/order", "r");
	int count = 0;

	if (!f)
		fail("open", "order");
	while (count < 64 && fscanf(f, "%63[a-zA-Z0-9_] ", names[count]) == 1)
		count++;
	if (!feof(f) || count < 1 || count >= 64)
		fail("parse", "order");
	fclose(f);
	for (int round = 1; round <= 2; round++) {
		for (int i = 0; i < count; i++) {
			char path[128];
			snprintf(path, sizeof(path), "/modules/%.63s.ko", names[i]);
			int fd = open(path, O_RDONLY | O_CLOEXEC);

			if (fd < 0 || syscall(SYS_finit_module, fd, "", 0))
				fail("load", names[i]);
			close(fd);
			snprintf(path, sizeof(path), "/sys/module/%.63s", names[i]);
			expect_path(path, 1);
		}
#ifndef GUEST_LOADER_TEST
		expect_path("/sys/bus/houji-swr", 1);
		expect_path("/sys/bus/gprbus", 1);
		expect_path("/sys/bus/platform/drivers/msm-ext-disp", 1);
		expect_path("/sys/bus/rpmsg/drivers/houji-gpr", 1);
		expect_path("/sys/bus/i2c/drivers/houji-cs35l41", 1);
		check_card();
#endif
		expect_path("/sys/bus/soundwire", 1);
		dprintf(logfd, "<5>HOUJI-VM: round %d loaded %d\n", round, count);
		for (int i = count - 1; i >= 0; i--) {
			char path[128];

			if (syscall(SYS_delete_module, names[i], O_NONBLOCK))
				fail("unload", names[i]);
			snprintf(path, sizeof(path), "/sys/module/%.63s", names[i]);
			expect_path(path, 0);
		}
		expect_path("/sys/bus/houji-swr", 0);
		expect_path("/sys/bus/gprbus", 0);
		expect_path("/sys/kernel/snd_card", 0);
		expect_path("/sys/bus/soundwire", 1);
		/* External modules set TAINT_OOT_MODULE. No other new flags allowed. */
		if ((taint() & ~(1UL << 12)) != (start & ~(1UL << 12)))
			fail("new taint", "kernel");
		dprintf(logfd, "<5>HOUJI-VM: round %d unloaded %d\n", round, count);
	}
	dprintf(logfd, "<5>HOUJI-VM: PASS\n");
	reboot(RB_POWER_OFF);
	return 1;
}
