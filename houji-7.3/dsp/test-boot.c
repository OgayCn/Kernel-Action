// SPDX-License-Identifier: GPL-2.0-only
/* PID 1 in an isolated QEMU guest. Only synthetic remoteproc instances. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) { \
	dprintf(2, "CLOSURE_FAIL DSP line=%d errno=%d\n", __LINE__, errno); \
	if (getpid() == 1) reboot(RB_POWER_OFF); \
	_exit(1); \
} } while (0)
#define A "/sys/kernel/ci_adsp/boot"
#define C "/sys/kernel/ci_cdsp/boot"
#define RP "/sys/class/remoteproc/remoteproc"

static void value(const char *path, const char *want, size_t n)
{
	char buf[64];
	int fd = open(path, O_RDONLY | O_CLOEXEC);

	CHECK(fd >= 0 && read(fd, buf, sizeof(buf)) == (ssize_t)n);
	CHECK(!memcmp(buf, want, n) && !close(fd));
}

static void command(const char *path, const char *str, int err)
{
	int fd = open(path, O_WRONLY | O_CLOEXEC);
	struct stat st;

	CHECK(fd >= 0 && !fstat(fd, &st) && (st.st_mode & 0777) == 0200);
	ssize_t rc = write(fd, str, strlen(str));
	CHECK(err ? (rc == -1 && errno == err) : rc == (ssize_t)strlen(str));
	CHECK(!close(fd));
}

static void parallel(const char *path)
{
	pid_t pids[8];

	for (unsigned i = 0; i < 8; i++) {
		pids[i] = fork();
		CHECK(pids[i] >= 0);
		if (!pids[i]) {
			command(path, "1\n", 0);
			_exit(0);
		}
	}
	for (unsigned i = 0; i < 8; i++) {
		int status;

		CHECK(waitpid(pids[i], &status, 0) == pids[i]);
		CHECK(WIFEXITED(status) && WEXITSTATUS(status) == 0);
	}
}

int main(void)
{
	CHECK(getpid() == 1);
	CHECK(!mount("sysfs", "/sys", "sysfs", 0, NULL));
	value("/sys/firmware/devicetree/base/compatible", "linux,dummy-virt", sizeof("linux,dummy-virt"));
	CHECK(!mount("proc", "/proc", "proc", 0, NULL));
	CHECK(!mount("devtmpfs", "/dev", "devtmpfs", 0, NULL));
	int fd = open("/houji_dsp_test.ko", O_RDONLY | O_CLOEXEC);
	CHECK(fd >= 0 && !syscall(SYS_finit_module, fd, "", 0) && !close(fd));
	value(RP "0/name", "ci_adsp\n", 8);
	value(RP "1/name", "ci_cdsp\n", 8);
	value(RP "0/state", "offline\n", 8);
	value(RP "1/state", "running\n", 8);
	command(A, "1x", EINVAL);
	command(A, "2", EINVAL);
	command(A, "1\n\n", EINVAL);
	command(A, "0", 0);
	command(A, "1", EIO);
	value(RP "0/state", "offline\n", 8);
	parallel(A);
	value(RP "0/state", "running\n", 8);
	command(A, "0", EIO);
	value(RP "0/state", "running\n", 8);
	command(A, "1", 0);
	command(A, "0\n", 0);
	command(A, "0", 0);
	value(RP "0/state", "offline\n", 8);
	dprintf(1, "DSP_OK failed start and stop retried, 8 writers\n");
	command(C, "0", 0);
	parallel(C);
	command(C, "0", 0);
	value(RP "1/state", "running\n", 8);
	dprintf(1, "DSP_OK independent owner retained\n");
	command(A, "1", 0);
	command(C, "1", 0);
	CHECK(!syscall(SYS_delete_module, "houji_dsp_test", O_NONBLOCK));
	CHECK(access(A, F_OK) == -1 && errno == ENOENT);
	CHECK(access(C, F_OK) == -1 && errno == ENOENT);
	CHECK(access(RP "0", F_OK) == -1 && errno == ENOENT);
	CHECK(access(RP "1", F_OK) == -1 && errno == ENOENT);
	dprintf(1, "DSP_OK unload with both requests active\n");
	reboot(RB_POWER_OFF);
	return 1;
}
