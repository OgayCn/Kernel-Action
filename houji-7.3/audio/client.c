// SPDX-License-Identifier: GPL-2.0-only
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/syscall.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) { \
	dprintf(1, "AUDIO_FAIL %d %s errno=%d\n", __LINE__, #x, errno); \
	reboot(RB_POWER_OFF); _exit(1); \
} } while (0)

static void syswrite(const char *file)
{
	const char card[] = "audio-test-card";
	int fd = open(file, O_WRONLY);

	CHECK(fd >= 0);
	CHECK(write(fd, card, sizeof(card) - 1) == (ssize_t)sizeof(card) - 1);
	close(fd);
}

static void check_pcm(int kmsg)
{
	static const char expected[] =
		"00-00: MultiMedia1 Playback (*) :  : playback 1\n"
		"00-02: MultiMedia3 Capture (*) :  : capture 1\n";
	char data[4096];
	int fd;
	ssize_t n;

	for (int i = 0; i < 100; ++i) {
		fd = open("/proc/asound/pcm", O_RDONLY);
		if (fd >= 0) {
			n = read(fd, data, sizeof(data) - 1);
			close(fd);
			CHECK(n >= 0);
			data[n] = 0;
			if (strstr(data, "MultiMedia1 Playback") && strstr(data, "MultiMedia3 Capture")) {
				CHECK(n == sizeof(expected) - 1 && !memcmp(data, expected, n));
				/* Keep userspace and driver records on the same printk queue. */
				char *split = strchr(data, '\n');
				*split++ = 0;
				CHECK(dprintf(kmsg, "<5>CI_PCM %s\n", data) > 0);
				CHECK(dprintf(kmsg, "<5>CI_PCM %s", split) > 0);
				CHECK(dprintf(kmsg, "<5>AUDIO_PCM registered\n") > 0);
				return;
			}
		}
		usleep(50000);
	}
	CHECK(0);
}

int main(void)
{
	static const char *const modules[] = {
		"apr.ko", "snd-q6dsp-common.ko", "snd-q6apm.ko",
		"q6apm-lpass-dais.ko", "snd-soc-qcom-common.ko", "fixture.ko",
	};
	if (getpid() != 1)
		return 1;
	CHECK(!mount("sysfs", "/sys", "sysfs", 0, NULL));
	CHECK(!mount("proc", "/proc", "proc", 0, NULL));
	int fd = open("/sys/firmware/devicetree/base/model", O_RDONLY);
	char model[64] = {};
	CHECK(fd >= 0 && read(fd, model, sizeof(model)) == sizeof("linux,dummy-virt"));
	CHECK(!strcmp(model, "linux,dummy-virt"));
	close(fd);
	int kmsg = open("/dev/kmsg", O_WRONLY);
	CHECK(kmsg >= 0);
	for (size_t i = 0; i < sizeof(modules) / sizeof(*modules); ++i) {
		dprintf(1, "loading %s\n", modules[i]);
		fd = open(modules[i], O_RDONLY);
		CHECK(fd >= 0 && !syscall(SYS_finit_module, fd, "", 0));
		close(fd);
	}
	check_pcm(kmsg);
	syswrite("/sys/bus/platform/drivers/houji-ci/unbind");
	syswrite("/sys/bus/platform/drivers/houji-ci/bind");
	check_pcm(kmsg);
	syswrite("/sys/bus/platform/drivers/houji-ci/unbind");
	CHECK(dprintf(kmsg, "<5>AUDIO_OK\n") > 0);
	close(kmsg);
	reboot(RB_POWER_OFF);
	return 1;
}
