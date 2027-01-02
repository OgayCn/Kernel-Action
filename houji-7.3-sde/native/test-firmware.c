// SPDX-License-Identifier: GPL-2.0-only
// Disposable QEMU PID 1. Use the upstream firmware selftest driver, never a GPU.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/loop.h>
#include <linux/netlink.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/sendfile.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) { \
	dprintf(2, "FW_FAIL %d %s errno=%d\n", __LINE__, #x, errno); \
	if (getpid() == 1) reboot(RB_POWER_OFF); \
	_exit(1); \
} } while (0)
#define FORCE "/proc/sys/kernel/firmware_config/force_sysfs_fallback"
#define TRIGGER "/sys/class/misc/test_firmware/trigger_request"
#define ASYNC "/sys/class/misc/test_firmware/trigger_async_request"

static int file(const char *path, int flags)
{
	int fd = open(path, flags | O_CLOEXEC);
	CHECK(fd >= 0);
	return fd;
}

static void put(int fd, const char *s)
{
	CHECK(write(fd, s, strlen(s)) == (ssize_t)strlen(s));
}

static void set(const char *path, const char *s)
{
	int fd = file(path, O_WRONLY);
	put(fd, s);
	CHECK(close(fd) == 0);
}

static void check_value(const char *path, const char *value, size_t n)
{
	char buf[96];
	int fd = file(path, O_RDONLY);
	CHECK(read(fd, buf, sizeof(buf)) == (ssize_t)n);
	CHECK(!memcmp(buf, value, n));
	close(fd);
}

static void request(const char *name, int missing, int async)
{
	int fd = file(async ? ASYNC : TRIGGER, O_WRONLY);
	ssize_t rc = write(fd, name, strlen(name));
	// lib/test_firmware.c maps a NULL async callback to ENOMEM.
	if (missing)
		CHECK(rc == -1 && errno == (async ? ENOMEM : ENOENT));
	else
		CHECK(rc == (ssize_t)strlen(name));
	close(fd);
}

static void expect_add(int sock, const char *name)
{
	char target[96], buf[8192];
	snprintf(target, sizeof(target), "FIRMWARE=%s", name);
	// Ignore unrelated kernel events, including remove from the last case.
	for (int n = 0; n < 256; n++) {
		struct pollfd p = { .fd = sock, .events = POLLIN };
		struct sockaddr_nl from = {0};
		socklen_t len = sizeof(from);
		CHECK(poll(&p, 1, 5000) == 1);
		ssize_t got = recvfrom(sock, buf, sizeof(buf), MSG_TRUNC,
				       (struct sockaddr *)&from, &len);
		CHECK(got > 0 && got <= (ssize_t)sizeof(buf) && !buf[got - 1]);
		CHECK(len == sizeof(from) && from.nl_pid == 0);
		int add = 0, fw = 0, match = 0;
		for (char *s = buf; s < buf + got; s += strlen(s) + 1) {
			add |= !strcmp(s, "ACTION=add");
			fw |= !strcmp(s, "SUBSYSTEM=firmware");
			match |= !strcmp(s, target);
		}
		if (add && fw && match)
			return;
	}
	CHECK(0);
}

static void compare(int input, size_t size)
{
	unsigned char a[4096], b[4096];
	int result = file("/dev/test_firmware", O_RDONLY);
	if (size)
		CHECK(lseek(input, 0, SEEK_SET) == 0);
	while (size) {
		ssize_t count = size > sizeof(a) ? sizeof(a) : size;
		CHECK(read(input, a, count) == count);
		CHECK(read(result, b, count) == count);
		CHECK(!memcmp(a, b, count));
		size -= count;
	}
	CHECK(read(result, b, 1) == 0);
	close(result);
}

enum mode { SYNC_LOAD, ASYNC_LOAD, ASYNC_BEFORE_MOUNT };

static void transfer(int sock, const char *name, size_t size, enum mode mode)
{
	char path[160];
	int source = -1, status;
	pid_t child = fork();
	CHECK(child >= 0);
	if (!child) {
		request(name, !size, mode != SYNC_LOAD);
		_exit(0);
	}
	expect_add(sock, name);
	snprintf(path, sizeof(path), "/sys/class/firmware/%s/loading", name);
	int loading = file(path, O_WRONLY);
	snprintf(path, sizeof(path), "/sys/class/firmware/%s/data", name);
	int data = file(path, O_WRONLY);
	snprintf(path, sizeof(path), "/supply/%s", name);
	if (mode == ASYNC_BEFORE_MOUNT) {
		// Four Android-style retry intervals. No remote processor or real firmware.
		for (int i = 0; i < 4; i++) {
			CHECK(access(path, F_OK) == -1 && errno == ENOENT);
			CHECK(waitpid(child, &status, WNOHANG) == 0);
			CHECK(!usleep(100000));
		}
		CHECK(!mount("/dev/loop0", "/supply", "erofs",
			     MS_RDONLY | MS_NOEXEC | MS_NODEV | MS_NOSUID, NULL));
		dprintf(1, "FW_OK delayed mount 4\n");
	}
	if (!size) {
		CHECK(access(path, F_OK) == -1 && errno == ENOENT);
		put(loading, "-1");
	} else {
		struct stat st;
		source = file(path, O_RDONLY);
		CHECK(!fstat(source, &st) && st.st_size == (off_t)size);
		// Same single sendfile as AOSP 17 LoadFirmware. Reject short copies.
		put(loading, "1");
		ssize_t copied = sendfile(data, source, NULL, size);
		dprintf(1, "FW_COPY %s %zd/%zu\n", name, copied, size);
		CHECK(copied == (ssize_t)size);
		put(loading, "0");
	}
	close(data);
	close(loading);
	CHECK(waitpid(child, &status, 0) == child && WIFEXITED(status) && !WEXITSTATUS(status));
	compare(source, size);
	if (source != -1)
		close(source);
	dprintf(1, "FW_OK %s %zu\n", name, size);
}

int main(void)
{
	CHECK(getpid() == 1);
	CHECK(!mount("sysfs", "/sys", "sysfs", 0, NULL));
	check_value("/sys/firmware/devicetree/base/model", "linux,dummy-virt", sizeof("linux,dummy-virt"));
	CHECK(!mount("proc", "/proc", "proc", 0, NULL));
	CHECK(!mount("devtmpfs", "/dev", "devtmpfs", 0, NULL));
	int loop = file("/dev/loop0", O_RDONLY);
	int image = file("/fixture.erofs", O_RDONLY);
	CHECK(ioctl(loop, LOOP_SET_FD, image) == 0);
	int mod = file("/test_firmware.ko", O_RDONLY);
	CHECK(!syscall(SYS_finit_module, mod, "", 0));
	close(mod);
	check_value(FORCE, "0\n", 2);
	check_value("/proc/sys/kernel/firmware_config/ignore_sysfs_fallback", "0\n", 2);
	set("/sys/class/firmware/timeout", "10");
	request("ci-sqe", 1, 0);
	compare(-1, 0);
	request("ci-late", 1, 1);
	compare(-1, 0);
	dprintf(1, "FW_OK before 0\n");
	int sock = socket(AF_NETLINK, SOCK_DGRAM | SOCK_CLOEXEC, NETLINK_KOBJECT_UEVENT);
	struct sockaddr_nl addr = { .nl_family = AF_NETLINK, .nl_groups = 1 };
	CHECK(sock >= 0 && !bind(sock, (struct sockaddr *)&addr, sizeof(addr)));
	set(FORCE, "1");
	transfer(sock, "ci-late", 8193, ASYNC_BEFORE_MOUNT);
	transfer(sock, "ci-no-async", 0, ASYNC_LOAD);
	transfer(sock, "ci-late", 8193, ASYNC_LOAD);
	transfer(sock, "ci-sqe", 85364, SYNC_LOAD);
	transfer(sock, "ci-gmu", 78588, SYNC_LOAD);
	transfer(sock, "ci-absent", 0, SYNC_LOAD);
	transfer(sock, "ci-zap", 12088, SYNC_LOAD);
	set(FORCE, "0");
	CHECK(!umount("/supply"));
	CHECK(ioctl(loop, LOOP_CLR_FD, 0) == 0);
	dprintf(1, "FW_OK done\n");
	reboot(RB_POWER_OFF);
	return 1;
}
