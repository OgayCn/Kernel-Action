// SPDX-License-Identifier: GPL-2.0-only
/* QEMU only. Exercise patch 0083 with a pair of linear N3 XRGB8888 buffers.
 * CPU access and lifetime checks do not exercise device DMA or the SMMU.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

enum { LINE = 1200 * 4, HEIGHT = 2670, SIZE = LINE * HEIGHT };

static void check(int ok, const char *op)
{
	if (!ok) {
		perror(op);
		exit(1);
	}
}

static void cpu_sync(int fd, uint64_t flags)
{
	struct dma_buf_sync sync = { .flags = flags };
	int rc;

	do {
		rc = ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync);
	} while (rc < 0 && (errno == EINTR || errno == EAGAIN));
	check(rc == 0, "DMA_BUF_IOCTL_SYNC");
}

static int allocate(int heap, size_t len)
{
	struct dma_heap_allocation_data data = {
		.len = len, .fd_flags = O_CLOEXEC | O_RDWR,
	};

	check(ioctl(heap, DMA_HEAP_IOCTL_ALLOC, &data) == 0, "DMA_HEAP_IOCTL_ALLOC");
	int flags = fcntl(data.fd, F_GETFD);
	check(flags >= 0, "F_GETFD");
	if (!(flags & FD_CLOEXEC) || lseek(data.fd, 0, SEEK_END) != (off_t)len) {
		fprintf(stderr, "unexpected fd flags or dma-buf size\n");
		exit(1);
	}
	return data.fd;
}

static void rows(int fd, size_t len, uint32_t tag, int write_pixels)
{
	uint64_t access = write_pixels ? DMA_BUF_SYNC_WRITE : DMA_BUF_SYNC_READ;
	int prot = write_pixels ? PROT_READ | PROT_WRITE : PROT_READ;
	uint32_t *pixels = mmap(NULL, len, prot, MAP_SHARED, fd, 0);
	int bad = -1;

	check(pixels != MAP_FAILED, "mmap");
	cpu_sync(fd, DMA_BUF_SYNC_START | access);
	/* Touch both ends of each line. Include the last pixel before padding. */
	for (int y = 0; y < HEIGHT; y++) {
		uint32_t *row = pixels + y * LINE / sizeof(*pixels);
		uint32_t color = tag + y;
		size_t last = LINE / sizeof(*pixels) - 1;

		if (write_pixels) {
			row[0] = color;
			row[last] = ~color;
		} else if (row[0] != color || row[last] != ~color) {
			bad = y;
			break;
		}
	}
	cpu_sync(fd, DMA_BUF_SYNC_END | access);
	check(munmap(pixels, len) == 0, "munmap");
	if (bad >= 0) {
		fprintf(stderr, "dma-buf mismatch at line %d\n", bad);
		exit(1);
	}
}

int main(void)
{
	static const char *const paths[] = {
		"/dev/dma_heap/qcom,system",
		"/dev/dma_heap/qcom,system-movable",
		"/dev/dma_heap/qcom,display",
		"/dev/dma_heap/qcom,system-uncached",
	};
	long page = sysconf(_SC_PAGESIZE);
	check(page > 0, "page size");
	size_t len = (SIZE + page - 1) / page * page;

	for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]); i++) {
		int heap = open(paths[i], O_RDONLY | O_CLOEXEC);
		check(heap >= 0, paths[i]);
		int front = allocate(heap, len);
		int back = allocate(heap, len);
		check(close(heap) == 0, "close heap");
		rows(front, len, 0x550000, 1);
		rows(back, len, 0xaa0000, 1);
		rows(front, len, 0x550000, 0);
		check(close(front) == 0, "close front");
		rows(back, len, 0xaa0000, 0);
		check(close(back) == 0, "close back");
		printf("DMA-TEST: %s two %zu-byte buffers ok\n", paths[i], len);
	}
	return 0;
}
