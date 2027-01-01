/* SPDX-License-Identifier: GPL-2.0-only */
/* QEMU PID 1. The platform has no phone buses or remote DSP. */
#include <sys/wait.h>

static void android_lookup(const char *mode)
{
	int status;
	pid_t pid;

	presence("/sys/module/zsmalloc", 0);
	presence("/sys/module/zram", 0);
	pid = fork();
	CHECK(pid >= 0);
	if (!pid) {
		execl("/lookup", "lookup", mode, (char *)NULL);
		_exit(127);
	}
	CHECK(waitpid(pid, &status, 0) == pid);
	CHECK(WIFEXITED(status) && WEXITSTATUS(status) == 0);
	presence("/sys/module/zsmalloc", 1);
	presence("/sys/module/zram", 1);
	presence("/sys/block/zram0", 1);
	dprintf(logfd, "<5>HOUJI-LOOKUP: %s loaded zsmalloc and zram\n", mode);
}

static void base_ready(void)
{
	presence("/sys/module/zsmalloc", 1);
	presence("/sys/block/zram0", 1);
	presence("/sys/module/fastrpc", 1);
	presence("/sys/bus/rpmsg/drivers/qcom,fastrpc", 1);
	presence("/sys/bus/soundwire", 1);
}

#ifndef GUEST_LOADER_TEST
static void audio_state(int loaded)
{
	const char *state = "/sys/kernel/snd_card/card_state";
	char status[8] = {0};

	base_ready();
	presence("/sys/bus/houji-swr", loaded);
	presence("/sys/bus/gprbus", loaded);
	presence("/sys/bus/rpmsg/drivers/houji-gpr", loaded);
	presence("/sys/bus/i2c/drivers/houji-cs35l41", loaded);
	presence("/sys/bus/platform/drivers/msm-ext-disp", loaded);
	presence("/sys/kernel/snd_card", loaded);
	if (loaded) {
		int fd = open(state, O_RDONLY);

		CHECK(fd >= 0 && read(fd, status, sizeof(status)) == 1);
		CHECK(status[0] == '0');
		CHECK(!close(fd));
	}
}

static void audio_group(int load)
{
	static char names[35][64];
	FILE *fp = fopen("/audio.order", "r");

	CHECK(fp);
	for (int i = 0; i < 35; i++)
		CHECK(fscanf(fp, "%63[a-zA-Z0-9_] ", names[i]) == 1);
	CHECK(feof(fp));
	fclose(fp);
	for (int i = 0; i < 35; i++)
		module(names[load ? i : 34-i], load);
	audio_state(load);
}

static void touch_group(int load)
{
	module(load ? CORE : TCM, load);
	module(load ? TCM : CORE, load);
	presence("/sys/bus/platform/drivers/houji-touch-core", load);
	presence("/sys/bus/platform/drivers/houji-tcm-child", load);
	presence("/sys/bus/spi/drivers/houji-n3-tcm", load);
	check_nodes(0);
}

/* Remove one group while the other is still present. Reverse order on round two. */
static void coexist(int round)
{
	struct view retained;

	audio_state(0);
	if (round == 1) {
		audio_group(1);
		touch_group(1);
		exercise();
		audio_state(1);
		module(PEER, 1);
		acquire(&retained, 48);
		audio_group(0);
		CHECK(!ioctl(retained.touch, AREA, 1UL));
		check_status();
		module(PEER, 0);
		disconnected(&retained);
		release_view(&retained, 48);
		touch_group(0);
	} else {
		touch_group(1);
		module(PEER, 1);
		acquire(&retained, 64);
		audio_group(1);
		CHECK(!ioctl(retained.touch, AREA, 2UL));
		check_status();
		module(PEER, 0);
		disconnected(&retained);
		release_view(&retained, 64);
		exercise();
		touch_group(0);
		audio_state(1);
		audio_group(0);
	}
	base_ready();
	dprintf(logfd, "<5>HOUJI-VM: round %d complete\n", round);
}
#endif
