// SPDX-License-Identifier: GPL-2.0-only
/* Run the complete kmstest main() with two memory-backed pictures, a fake
 * monotonic clock and DRM events. On Linux one case uses real SIGUSR1.
 */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifdef __linux__
#include <signal.h>
#else
#define sigset_t int
#define SIGUSR1 10
#define SIGUSR2 12
#define SIG_BLOCK 0
#define sigemptyset(p) (*(p) = 0)
#define sigaddset(p, sig) (*(p) |= 1 << (sig), 0)
#define sigprocmask(how, p, old) (*(p) != ((1 << SIGUSR1) | (1 << SIGUSR2)))
#define sigpending(p) (*(p) = 0)
#define sigismember(p, sig) (!!(*(p) & (1 << (sig))))
#endif

enum {
	DRM_IOCTL_VERSION, DRM_IOCTL_MODE_GETRESOURCES, DRM_IOCTL_MODE_GETCONNECTOR,
	DRM_IOCTL_MODE_GETENCODER, DRM_IOCTL_MODE_CREATE_DUMB, DRM_IOCTL_MODE_ADDFB2,
	DRM_IOCTL_MODE_MAP_DUMB, DRM_IOCTL_MODE_SETCRTC, DRM_IOCTL_MODE_PAGE_FLIP,
	DRM_IOCTL_WAIT_VBLANK, DRM_MODE_CONNECTOR_DSI, DRM_FORMAT_XRGB8888,
	DRM_MODE_PAGE_FLIP_EVENT, _DRM_VBLANK_HIGH_CRTC_SHIFT, _DRM_VBLANK_RELATIVE,
	DRM_EVENT_FLIP_COMPLETE, DRM_MODE_TYPE_PREFERRED, POLLIN, O_WRONLY, O_CLOEXEC = 64, O_RDWR = 2, O_RDONLY = 0
};
struct pollfd { int fd, events, revents; };
struct drm_version { char *name; size_t name_len; };
enum { DRM_MODE_CONNECTOR_VIRTUAL = 15, DRM_MODE_TYPE_USERDEF = 32,
       DRM_MODE_FLAG_PHSYNC = 1, DRM_MODE_FLAG_NVSYNC = 8 };
struct drm_mode_modeinfo {
	uint32_t hdisplay, vdisplay, vrefresh, type, clock, hsync_start, hsync_end, htotal;
	uint32_t vsync_start, vsync_end, vtotal, flags;
	char name[32];
};
struct drm_mode_card_res {
	uintptr_t connector_id_ptr, crtc_id_ptr, encoder_id_ptr;
	uint32_t count_connectors, count_crtcs, count_encoders;
};
struct drm_mode_get_connector {
	uint32_t connector_id, connector_type, connection, count_modes, count_encoders, encoder_id;
	uintptr_t modes_ptr, encoders_ptr;
};
struct drm_mode_get_encoder { uint32_t encoder_id, possible_crtcs; };
struct drm_mode_create_dumb { uint32_t width, height, bpp, pitch, handle; uint64_t size; };
struct drm_mode_map_dumb { uint32_t handle, offset; };
struct drm_mode_fb_cmd2 {
	uint32_t width, height, pixel_format, handles[4], pitches[4], fb_id, flags, offsets[4];
	uint64_t modifier[4];
};
struct drm_mode_crtc {
	uint32_t crtc_id, fb_id, count_connectors, mode_valid;
	uintptr_t set_connectors_ptr;
	struct drm_mode_modeinfo mode;
};
struct drm_mode_crtc_page_flip { uint32_t crtc_id, fb_id, flags; uint64_t user_data; };
struct drm_event { uint32_t type, length; };
struct drm_event_vblank {
	struct drm_event base;
	uint64_t user_data;
	uint32_t tv_sec, tv_usec, sequence, crtc_id;
};
union drm_wait_vblank { struct { uint32_t type; } request; struct { uint32_t sequence; } reply; };

static uint32_t image[2][400][65], sequence = UINT32_MAX - 241;
static int opened, allocated, modeset, snapshots, flips, waiting;
static uint64_t us;
static int prime_case(void) { return !strncmp(getenv("SCENARIO"), "prime-", 6); }
static int is(const char *name) { return !strcmp(getenv("SCENARIO") + (prime_case() ? 6 : 0), name); }
static int virtual_card(void) { return !strncmp(getenv("SCENARIO"), "dma-vkms", 8); }
#include "kmstest-dmabuf.h"
static int device(const char *path, int flags)
{
	if (!strcmp(path, "/dev/dma_heap/qcom,system"))
		return open_heap(flags);
	if (opened && !strncmp(path, "/dev/dri/card", 13))
		return -1;
	assert(!strcmp(path, "/dev/dri/card0") && ++opened == 1);
#ifdef __linux__
	if (prime_case()) {
		sigset_t mask;
		assert(!sigprocmask(SIG_BLOCK, NULL, &mask) && sigismember(&mask, SIGUSR1) == 1 &&
		       sigismember(&mask, SIGUSR2) == 1);
	}
#endif
	if (dma_case())
		assert(!atexit(check_cleanup));
	return 9;
}

static void picture(int n)
{
	if (dma_case()) {
		dma_picture(n & 1, n > 240 ? 480 - n : n);
		return;
	}
	/* Width 64, height 400: the marker moves exactly one row per flip. */
	int line = 60 + (n > 240 ? 480 - n : n);
	for (int y = 0; y < 400; y++) {
		int white = y < 8 || y >= 392 || (y >= line && y < line + 24);
		assert(image[n & 1][y][10] == (white ? 0xffffff : 0xffff00));
		assert(image[n & 1][y][64] == 0);
	}
}
static int control(int fd, unsigned long req, void *arg)
{
	if (dma_case() && (req >= DMA_HEAP_IOCTL_ALLOC || req == DRM_IOCTL_MODE_ADDFB2)) {
		int rc = dma_control(fd, req, arg);
		if (req == DRM_IOCTL_MODE_RMFB && virtual_card()) {
			assert(flips == 240 && snapshots == 2 && !pending_flip && modeset == 1);
			assert(external[0].ends == 121 && external[1].ends == 121);
			if (is("dma-vkms-rmfb"))
				return fail_io();
		}
		return rc;
	}
	assert(fd == 9);
	switch (req) {
	case DRM_IOCTL_VERSION:
		strcpy(((struct drm_version *)arg)->name, virtual_card() ? "vkms" : "msm_drm");
		break;
	case DRM_IOCTL_MODE_GETRESOURCES: {
		struct drm_mode_card_res *p = arg;
		p->count_connectors = p->count_crtcs = 1;
		*(uint32_t *)p->connector_id_ptr = 42;
		*(uint32_t *)p->crtc_id_ptr = 77;
		break;
	}
	case DRM_IOCTL_MODE_GETCONNECTOR: {
		struct drm_mode_get_connector *p = arg;
		p->connector_type = DRM_MODE_CONNECTOR_DSI;
		if (virtual_card() && !is("dma-vkms-dsi") && !(is("dma-vkms-switch") && p->modes_ptr))
			p->connector_type = DRM_MODE_CONNECTOR_VIRTUAL;
		p->count_encoders = p->count_modes = p->connection = p->encoder_id = 1;
		if (p->modes_ptr) {
			struct drm_mode_modeinfo *mode = (void *)p->modes_ptr;
			mode->hdisplay = dma_case() && !is("dma-size") ? 1200 : 64;
			mode->vdisplay = dma_case() ? 2670 : 400;
			if (virtual_card()) {
				mode->hdisplay = 1024;
				mode->vdisplay = 768;
			}
		}
		break;
	}
	case DRM_IOCTL_MODE_GETENCODER:
		((struct drm_mode_get_encoder *)arg)->possible_crtcs = 1;
		break;
	case DRM_IOCTL_MODE_CREATE_DUMB: {
		struct drm_mode_create_dumb *p = arg;
		assert(!dma_case() && allocated < 2);
		p->handle = ++allocated;
		p->pitch = sizeof(image[0][0]);
		p->size = sizeof(image[0]);
		break;
	}
	case DRM_IOCTL_MODE_ADDFB2: {
		struct drm_mode_fb_cmd2 *p = arg;
		p->fb_id = p->handles[0];
		break;
	}
	case DRM_IOCTL_MODE_MAP_DUMB: {
		struct drm_mode_map_dumb *p = arg;
		p->offset = p->handle - 1;
		break;
	}
	case DRM_IOCTL_MODE_SETCRTC:
		if (virtual_card()) {
			struct drm_mode_modeinfo m = ((struct drm_mode_crtc *)arg)->mode;
			assert(m.type == DRM_MODE_TYPE_USERDEF && m.hdisplay == 1200 && m.vdisplay == 2670);
			assert(m.clock * 1000 == 60 * m.htotal * m.vtotal && m.vrefresh == 60);
			assert(m.hdisplay < m.hsync_start && m.hsync_start < m.hsync_end && m.hsync_end < m.htotal);
			assert(m.vdisplay < m.vsync_start && m.vsync_start < m.vsync_end && m.vsync_end < m.vtotal);
		}
		if (is("dma-modeset"))
			return fail_io();
		assert(++modeset == 1 && allocated == 2 && ((struct drm_mode_crtc *)arg)->fb_id == 1);
		picture(0);
		break;
	case DRM_IOCTL_WAIT_VBLANK:
		if (is("dma-vblank"))
			return fail_io();
		assert(modeset && flips == (snapshots + 1) / 2 * 240);
		if (++snapshots == 3 && is("rollback"))
			sequence--;
		if (is("counter-rollback")) {
			if (snapshots == 2)
				sequence += 7;
			if (snapshots == 3)
				sequence -= 4;
		}
		if (is("b26") || is("b26-jitter")) {
			assert(snapshots <= 2);
			sequence = snapshots == 1 ? 364 : 605;
		}
		((union drm_wait_vblank *)arg)->reply.sequence = sequence;
		break;
	case DRM_IOCTL_MODE_PAGE_FLIP: {
		struct drm_mode_crtc_page_flip *p = arg;
		assert(snapshots == (flips < 240 ? 1 : 3));
		picture(flips);
		if (is("dma-flip"))
			return fail_io();
		if (dma_case()) {
			assert(!pending_flip && !external[0].sync && !external[1].sync);
			pending_flip = 1;
		}
		flips++;
		assert(p->crtc_id == 77 && p->fb_id == 1 + (flips & 1) && p->user_data == flips);
		picture(flips);
		break;
	}
	default: abort();
	}
	return 0;
}

static int event_ready(struct pollfd *p, int ms)
{
	assert(p->fd == 9 && p->events == POLLIN && ms > 0 && ms <= 2000);
	if (is("dma-timeout"))
		return 0;
	if ((flips == 77 && is("forward-timeout")) || (flips == 241 && is("reverse-timeout")))
		return 0;
	p->revents = POLLIN;
	if (is("b26") || is("b26-jitter")) {
		us += 8333;
		if (is("b26-jitter") && flips == 100)
			us += 7000;
		if (is("b26-jitter") && flips == 101)
			us -= 7000;
	} else
		us += flips == 241 && is("late-event") ? 2100000 : virtual_card() ? 16667 : 10000;
	return 1;
}
static int event(void *dest)
{
	uint64_t stamp = is("old-time") && flips >= 241 ? 10000 * (flips - 240) : us;
	struct drm_event_vblank e = {
		.base = {DRM_EVENT_FLIP_COMPLETE, sizeof(e)}, .crtc_id = 77,
		.user_data = flips, .sequence = ++sequence,
		.tv_sec = stamp / 1000000, .tv_usec = stamp % 1000000,
	};
	if (is("stale-cookie") && flips == 241)
		e.user_data = 1;
	/* One possible placement of the single advance in the B26 summary. */
	if (is("b26") || is("b26-jitter")) {
		e.sequence = flips == 1 ? 364 : 365;
		e.tv_sec = 3;
		e.tv_usec = flips == 1 ? 0 : 8310;
	}
	if (((is("bad-forward") || is("dma-events")) && flips == 89) || (is("bad-reverse") && flips == 411))
		e.sequence--;
	pending_flip = 0;
	memcpy(dest, &e, sizeof(e));
	return sizeof(e);
}
static int command_pending(sigset_t *p)
{
	if (is("early"))
		return sigemptyset(p) || sigaddset(p, SIGUSR1);
	if (is("early-stop") || (waiting && is("both")))
		return sigemptyset(p) || sigaddset(p, SIGUSR2);
	return sigpending(p);
}
static int wait_command(const sigset_t *set, const struct timespec *ts)
{
	assert(sigismember(set, SIGUSR1) && sigismember(set, SIGUSR2) && snapshots == 2 && flips == 240);
	picture(240);
	if (prime_case()) {
		assert(!heap_open && !pending_flip && !card_closed);
		for (int i = 0; i < 2; i++)
			assert(external[i].fd && external[i].gem && external[i].fb && external[i].ends == 121);
		dma_picture(1, 239);
	}
	assert(ts->tv_sec == 180 - 30 * waiting && !ts->tv_nsec);
	waiting++;
#ifdef __linux__
	if (is("live") || is("live-stop"))
		return sigtimedwait(set, NULL, ts);
#endif
	if (is("stop"))
		return SIGUSR2;
	if (is("timeout") || is("cleanup")) {
		us += 180000000;
		errno = EAGAIN;
		return -1;
	}
	if ((is("interrupt") && waiting == 1) || is("interrupt-timeout")) {
		us += 30000000;
		errno = EINTR;
		return -1;
	}
	us += is("late-command") ? 180000000 : 1000000;
	return SIGUSR1;
}
#ifndef HOUJI_TEST_VKMS
static void held(void)
{
	assert(opened == 1 && allocated == 2 && modeset == 1);
	if (is("stop") || is("live-stop") || is("both")) {
		assert(flips == 240 && snapshots == 2 && waiting == 1);
		picture(240);
		exit(44);
	}
	if (is("b26") || is("b26-jitter")) {
		assert(flips == 240 && snapshots == 2 && !waiting);
		exit(43);
	}
	if (dma_case()) {
		int rounds = prime_case() ? 2 : 1;
		assert(flips == 240 * rounds && snapshots == 2 * rounds && !pending_flip);
		assert(waiting == (prime_case() ? (is("interrupt") ? 2 : 1) : 0));
		assert(external[0].ends == 1 + 120 * rounds && external[1].ends == 1 + 120 * rounds);
		assert(external[0].fb && external[1].fb && !heap_open);
		picture(flips);
		exit(0);
	}
	assert(flips == (is("single") ? 240 : 480));
	assert(snapshots == (is("single") ? 2 : 4));
	assert(waiting == (is("single") ? 0 : is("interrupt") ? 2 : 1));
	picture(flips);
	exit(0);
}

#endif

#define ioctl control
#define open(path, flags) device(path, flags)
#define close(fd) mock_close(fd)
#define sysconf(name) page_bytes()
#define munmap(p, n) unmap_buffer(p, n)
#define memcpy(dst, src, len) tracked_copy(dst, src, len)
#define write(fd, data, size) (-1)
#define read(fd, data, size) event(data)
#define poll(fd, nfds, ms) event_ready(fd, ms)
#define mmap(addr, size, prot, flags, fd, offset) \
	((fd) == 9 ? (void *)image[offset] : map_buffer(fd, size, prot, flags, offset))
#define clock_gettime(clock, p) do { (p)->tv_sec = us / 1000000; (p)->tv_nsec = (us % 1000000) * 1000; } while (0)
#define sleep(seconds) (us += 1000000 * (seconds))
#ifdef HOUJI_TEST_VKMS
#define pause() abort() /* The CI-only binary must never hold the display. */
#else
#define pause() held()
#endif
#undef sigpending
#define sigpending(p) command_pending(p)
#define sigtimedwait(p, info, ts) wait_command(p, ts)
#define ssize_t intptr_t
#include "kmstest.inc"
