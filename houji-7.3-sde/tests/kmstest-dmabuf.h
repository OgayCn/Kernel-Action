/* SPDX-License-Identifier: GPL-2.0-only */
/* Shared with the coexist harness. All fds here refer to memory in this process. */
enum {
	DMA_HEAP_IOCTL_ALLOC = 100, DMA_BUF_IOCTL_SYNC, DRM_IOCTL_PRIME_FD_TO_HANDLE,
	DRM_IOCTL_MODE_RMFB, DRM_IOCTL_GEM_CLOSE, DMA_BUF_SYNC_START = 0, DMA_BUF_SYNC_WRITE = 2,
	DMA_BUF_SYNC_END = 4, PROT_READ = 1, PROT_WRITE = 2, MAP_SHARED = 1,
};
#define MAP_FAILED ((void *)-1)
struct dma_heap_allocation_data { uint64_t len; uint32_t fd, fd_flags; uint64_t heap_flags; };
struct dma_buf_sync { uint64_t flags; };
struct drm_prime_handle { uint32_t handle, flags; int fd; };
struct drm_gem_close { uint32_t handle, pad; };
static struct imported {
	uint32_t *map;
	int fd, sync, ends, gem, fb, writes;
} external[2];
static int heap_open, card_closed, pending_flip, retries;
static int dma_case(void) { return prime_case() || !strncmp(getenv("SCENARIO"), "dma-", 4); }
static int fail_io(void) { errno = EIO; return -1; }
static long page_bytes(void) { return is("dma-page") ? -1 : is("dma-16k") ? 16384 : 4096; }
static size_t length(void)
{
	size_t page = page_bytes();
	return (4800 * 2670 + page - 1) / page * page;
}
static void check_cleanup(void)
{
	assert(card_closed == 1 && !heap_open && (!is("dma-retry") || retries == 2));
	for (int i = 0; i < 2; i++) {
		struct imported *b = &external[i];
		assert(!b->map && !b->fd && !b->sync && !b->gem && !b->fb);
	}
}
static int open_heap(int flags)
{
	assert(dma_case() && !heap_open && flags == (O_RDONLY | O_CLOEXEC));
	if (is("dma-heap"))
		return fail_io();
	heap_open = 1;
	return 8;
}
/* Use zero as the first allocation fd so ownership tests cannot rely on fd > 0. */
static int slot(int fd)
{
	assert(fd == 0 || fd == 11);
	return fd != 0;
}
static int mock_close(int fd)
{
	assert(dma_case());
	if (fd == 8) {
		assert(heap_open);
		heap_open = 0;
		if (is("heap-close"))
			return fail_io();
	} else if (fd == 9) {
		assert(++card_closed == 1 && !external[0].fd && !external[1].fd && !heap_open);
	} else {
		struct imported *b = &external[slot(fd)];
		assert(b->fd && !b->map && !b->sync && !b->gem && !b->fb);
		b->fd = 0;
	}
	return 0;
}
static void *map_buffer(int fd, size_t size, int prot, int flags, size_t offset)
{
	struct imported *b = &external[slot(fd)];
	assert(size == length() && !offset && prot == (PROT_READ | PROT_WRITE) && flags == MAP_SHARED);
	assert(b->fd && !b->map);
	if (slot(fd) && is("dma-map")) {
		errno = ENOMEM;
		return MAP_FAILED;
	}
	b->map = malloc(size);
	assert(b->map);
	memset(b->map, 0xa5, size);
	return b->map;
}
static int unmap_buffer(void *addr, size_t size)
{
	struct imported *b = &external[addr != external[0].map];
	assert(addr && b->map == addr && !b->sync && size == length());
	free(addr);
	b->map = NULL;
	return 0;
}
static void *tracked_copy(void *dst, const void *src, size_t n)
{
	for (int i = 0; i < 2; i++) {
		struct imported *b = &external[i];
		uintptr_t off = (uintptr_t)dst - (uintptr_t)b->map;
		if (b->map && off < length()) {
			assert(b->sync && !pending_flip && (!modeset || (flips & 1) != i));
			assert(off % 4800 == 0 && n == 4800 && off + n <= 4800 * 2670);
			b->writes++;
		}
	}
	return memcpy(dst, src, n);
}
static void dma_picture(int i, int frame)
{
	const uint32_t bars[] = { 0xffffff, 0xffff00, 0xffff, 0xff00, 0xff00ff, 0xff0000, 0xff, 0x202020 };
	const uint32_t *pixels = external[i].map;
	int pos = frame < 0 ? -24 : 60 + frame * 2510 / 240;
	assert(pixels && external[i].ends && !external[i].sync);
	for (int y = 0; y < 2670; y++) {
		int white = y < 8 || y >= 2662 || (y >= pos && y < pos + 24);
		for (int j = 0; j < 8; j++)
			assert(pixels[y * 1200 + 150 * j + 75] == (white ? 0xffffff : bars[j]));
	}
	assert(pixels[1200 * 2670] == 0xa5a5a5a5);
}
static int dma_control(int fd, unsigned long req, void *arg)
{
	assert(!card_closed);
	switch (req) {
	case DMA_HEAP_IOCTL_ALLOC: {
		struct dma_heap_allocation_data *p = arg;
		assert(fd == 8 && heap_open && allocated < 2 && p->len == length() && !p->fd);
		assert(p->fd_flags == (O_RDWR | O_CLOEXEC) && !p->heap_flags);
		if (allocated && is("dma-alloc"))
			return fail_io();
		if (allocated && is("dma-same-fd"))
			return 0;
		p->fd = allocated ? 11 : 0;
		external[allocated++].fd = 1;
		break;
	}
	case DMA_BUF_IOCTL_SYNC: {
		struct imported *b = &external[slot(fd)];
		uint64_t flags = ((struct dma_buf_sync *)arg)->flags;
		int end = flags == (DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
		assert(end || flags == (DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE));
		assert(b->map && b->sync == end && !pending_flip);
		if (modeset)
			assert(slot(fd) != (flips & 1) && b->ends == 1 + flips / 2);
		if (modeset && is("dma-retry") && retries < 2 && retries == end) {
			retries++;
			errno = end ? EAGAIN : EINTR;
			return -1;
		}
		if (modeset && is("dma-stuck")) {
			us += 500000;
			errno = EAGAIN;
			return -1;
		}
		if (!end) {
			if ((is("dma-start") && slot(fd)) || (is("dma-update-start") && modeset) ||
			    (is("reverse-start") && flips == 240))
				return fail_io();
			b->sync = 1;
			b->writes = 0;
		} else {
			/* Flip 241 reuses picture 239 unchanged. It still needs a sync pair. */
			if (prime_case() && flips == 240)
				assert(!b->writes);
			else
				assert(b->writes > 0 && (modeset ? b->writes <= 48 : b->writes >= 2670));
			b->sync = 0;
			if ((is("dma-end") && slot(fd)) || (is("dma-update-end") && modeset) ||
			    (is("reverse-end") && flips == 479))
				return fail_io();
			b->ends++;
		}
		break;
	}
	case DRM_IOCTL_PRIME_FD_TO_HANDLE: {
		struct drm_prime_handle *p = arg;
		int i = slot(p->fd);
		assert(fd == 9 && !p->flags && !p->handle && !external[i].gem);
		dma_picture(i, -i);
		if (i && is("dma-prime"))
			return fail_io();
		if (i && is("dma-same-gem")) {
			p->handle = 31;
			return 0;
		}
		p->handle = 31 + i;
		external[i].gem = 1;
		break;
	}
	case DRM_IOCTL_MODE_ADDFB2: {
		struct drm_mode_fb_cmd2 *p = arg;
		unsigned i = p->handles[0] - 31;
		assert(fd == 9 && i < 2 && external[i].gem && !external[i].fb);
		assert(p->pixel_format == DRM_FORMAT_XRGB8888 && p->width == 1200 && p->height == 2670);
		assert(p->pitches[0] == 4800 && !p->flags && !p->offsets[0] && !p->modifier[0]);
		for (int j = 1; j < 4; j++)
			assert(!p->handles[j] && !p->pitches[j] && !p->offsets[j] && !p->modifier[j]);
		if (i && is("dma-fb"))
			return fail_io();
		if (i && is("dma-same-fb")) {
			p->fb_id = 1;
			return 0;
		}
		p->fb_id = i + 1;
		external[i].fb = 1;
		break;
	}
	case DRM_IOCTL_MODE_RMFB: {
		unsigned i = *(uint32_t *)arg - 1;
		assert(fd == 9 && i < 2 && external[i].fb);
		assert(i || !external[1].fd);
		external[i].fb = 0;
		if (i && is("cleanup"))
			return fail_io();
		break;
	}
	case DRM_IOCTL_GEM_CLOSE: {
		unsigned i = ((struct drm_gem_close *)arg)->handle - 31;
		assert(fd == 9 && i < 2 && external[i].gem && !external[i].fb);
		external[i].gem = 0;
		break;
	}
	default: abort();
	}
	return 0;
}
