// SPDX-License-Identifier: GPL-2.0-only
/*
 * Smallest possible proof that the GPU works: no graphics library, just the
 * kernel driver. Lets the GPU write known values to memory and reads them
 * back with the CPU. Prints every step, so a hang shows where it happened.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/types.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#include "msm_kgsl.h"

#define CP_WAIT_MEM_WRITES	0x12
#define CP_MEM_WRITE		0x3d
#define VALUES			16
#define ROUNDS			200

static int kmsg = -1;

static void say(const char *fmt, ...)
{
	char buf[256];
	va_list ap;
	int n;

	va_start(ap, fmt);
	n = vsnprintf(buf, sizeof(buf) - 1, fmt, ap);
	va_end(ap);
	if (n > (int)sizeof(buf) - 2)
		n = sizeof(buf) - 2;
	buf[n++] = '\n';
	/* Level 0 reaches ramoops at once and survives a hard reset. */
	if (kmsg >= 0 && dprintf(kmsg, "<0>%.*s", n, buf) < 0)
		kmsg = -1;
	fwrite(buf, 1, n, stdout);
	fflush(stdout);
}

static uint32_t parity(uint32_t v)
{
	v ^= v >> 16;
	v ^= v >> 8;
	v ^= v >> 4;
	return (0x9669 >> (v & 0xf)) & 1;
}

static uint32_t pkt7(uint32_t op, uint32_t cnt)
{
	return 0x70000000u | cnt | parity(cnt) << 15 | op << 16 | parity(op) << 23;
}

static int step(const char *name, int ret)
{
	if (ret)
		say("KGSL-TEST: %s: FAILED, %s", name, strerror(errno));
	else
		say("KGSL-TEST: %s: ok", name);
	return ret;
}

static uint32_t *alloc_buffer(int fd, uint32_t *id, uint64_t *gpuaddr)
{
	struct kgsl_gpuobj_alloc a = { .size = 4096 };
	struct kgsl_gpuobj_info i = { 0 };
	void *p;

	if (ioctl(fd, IOCTL_KGSL_GPUOBJ_ALLOC, &a))
		return NULL;
	i.id = a.id;
	if (ioctl(fd, IOCTL_KGSL_GPUOBJ_INFO, &i))
		return NULL;
	p = mmap(NULL, a.mmapsize, PROT_READ | PROT_WRITE, MAP_SHARED, fd, (off_t)a.id * 4096);
	if (p == MAP_FAILED)
		return NULL;
	*id = a.id;
	*gpuaddr = i.gpuaddr;
	return p;
}

int main(int argc, char **argv)
{
	struct kgsl_devinfo info = { 0 };
	struct kgsl_device_getproperty prop = { KGSL_PROP_DEVICE_INFO, &info, sizeof(info) };
	struct kgsl_drawctxt_create ctx = {
		.flags = KGSL_CONTEXT_PREAMBLE | KGSL_CONTEXT_NO_GMEM_ALLOC |
			 KGSL_CONTEXT_PER_CONTEXT_TS | KGSL_CONTEXT_TYPE_GL << KGSL_CONTEXT_TYPE_SHIFT,
	};
	uint32_t *cmds, *data, cmd_id, data_id, round, i;
	/* "open" only starts the GPU and reads its properties; a number is the round count */
	int only_open = argc > 1 && !strcmp(argv[1], "open");
	uint32_t rounds = argc > 1 && !only_open ? strtoul(argv[1], NULL, 0) : ROUNDS;
	uint64_t cmd_addr, data_addr;
	struct timespec t0, t1;
	int fd;

	kmsg = open("/dev/kmsg", O_WRONLY);
	say("KGSL-TEST: opening the device starts the GPU");
	fd = open("/dev/kgsl-3d0", O_RDWR);
	if (step("1 open device", fd < 0))
		return 1;
	if (step("2 read properties", ioctl(fd, IOCTL_KGSL_DEVICE_GETPROPERTY, &prop)))
		return 2;
	say("KGSL-TEST: chip 0x%08x, gpu id %u, gmem %zu KB, mmu %u", info.chip_id, info.gpu_id,
	    (size_t)info.gmem_sizebytes / 1024, info.mmu_enabled);
	if (info.chip_id != 0x43051401 || !info.mmu_enabled) {
		say("KGSL-TEST: unexpected chip or no MMU");
		return 2;
	}
	if (only_open)
		return step("close device", close(fd)) ? 2 : 0;
	if (step("3 create context", ioctl(fd, IOCTL_KGSL_DRAWCTXT_CREATE, &ctx)))
		return 3;
	cmds = alloc_buffer(fd, &cmd_id, &cmd_addr);
	data = cmds ? alloc_buffer(fd, &data_id, &data_addr) : NULL;
	if (step("4 allocate and map memory", !data))
		return 4;

	clock_gettime(CLOCK_MONOTONIC, &t0);
	for (round = 1; round <= rounds; round++) {
		struct kgsl_command_object ib = { .gpuaddr = cmd_addr, .flags = KGSL_CMDLIST_IB, .id = cmd_id };
		struct kgsl_gpu_command sub = {
			.flags = KGSL_CMDBATCH_SUBMIT_IB_LIST,
			.cmdlist = (uintptr_t)&ib, .cmdsize = sizeof(ib), .numcmds = 1,
			.context_id = ctx.drawctxt_id,
		};
		struct kgsl_device_waittimestamp_ctxtid wait = { .context_id = ctx.drawctxt_id, .timeout = 5000 };
		uint32_t n = 0;

		memset(data, 0xee, 4096);
		cmds[n++] = pkt7(CP_MEM_WRITE, 2 + VALUES);
		cmds[n++] = (uint32_t)data_addr;
		cmds[n++] = data_addr >> 32;
		for (i = 0; i < VALUES; i++)
			cmds[n++] = round * 0x10001u + i;
		cmds[n++] = pkt7(CP_WAIT_MEM_WRITES, 0);
		__sync_synchronize();
		ib.size = n * 4;

		if (ioctl(fd, IOCTL_KGSL_GPU_COMMAND, &sub)) {
			step("5 submit commands", 1);
			return 5;
		}
		if (round == 1)
			step("5 submit commands", 0);
		wait.timestamp = sub.timestamp;
		if (ioctl(fd, IOCTL_KGSL_DEVICE_WAITTIMESTAMP_CTXTID, &wait)) {
			step("6 wait for the GPU", 1);
			return 6;
		}
		if (round == 1)
			step("6 wait for the GPU", 0);
		__sync_synchronize();
		for (i = 0; i < VALUES; i++) {
			if (data[i] != round * 0x10001u + i) {
				say("KGSL-TEST: 7 check result: FAILED, round %u word %u is 0x%08x, wanted 0x%08x",
				    round, i, data[i], round * 0x10001u + i);
				return 7;
			}
		}
		if (data[VALUES] != 0xeeeeeeee) {
			say("KGSL-TEST: 7 check result: FAILED, GPU wrote past the end");
			return 7;
		}
		if (round == 1)
			step("7 check result", 0);
	}
	clock_gettime(CLOCK_MONOTONIC, &t1);
	say("KGSL-TEST: PASSED, %u rounds in %ld ms", rounds,
	    (t1.tv_sec - t0.tv_sec) * 1000 + (t1.tv_nsec - t0.tv_nsec) / 1000000);
	return 0;
}
