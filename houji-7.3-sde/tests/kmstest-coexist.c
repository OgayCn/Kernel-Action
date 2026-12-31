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
#define SIG_BLOCK 0
#define sigemptyset(p) (*(p) = 0)
#define sigaddset(p, sig) (*(p) = sig, 0)
#define sigprocmask(how, p, old) (*(p) != SIGUSR1)
#define sigpending(p) (*(p) = 0)
#define sigismember(p, sig) (*(p) == sig)
#endif

enum {
	DRM_IOCTL_VERSION, DRM_IOCTL_MODE_GETRESOURCES, DRM_IOCTL_MODE_GETCONNECTOR,
	DRM_IOCTL_MODE_GETENCODER, DRM_IOCTL_MODE_CREATE_DUMB, DRM_IOCTL_MODE_ADDFB2,
	DRM_IOCTL_MODE_MAP_DUMB, DRM_IOCTL_MODE_SETCRTC, DRM_IOCTL_MODE_PAGE_FLIP,
	DRM_IOCTL_WAIT_VBLANK, DRM_MODE_CONNECTOR_DSI, DRM_FORMAT_XRGB8888,
	DRM_MODE_PAGE_FLIP_EVENT, _DRM_VBLANK_HIGH_CRTC_SHIFT, _DRM_VBLANK_RELATIVE,
	DRM_EVENT_FLIP_COMPLETE, DRM_MODE_TYPE_PREFERRED, POLLIN, O_WRONLY, O_CLOEXEC, O_RDWR
};
struct pollfd { int fd, events, revents; };
struct drm_version { char *name; size_t name_len; };
struct drm_mode_modeinfo { uint32_t hdisplay, vdisplay, vrefresh, type, clock; char name[32]; };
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
struct drm_mode_fb_cmd2 { uint32_t width, height, pixel_format, handles[4], pitches[4], fb_id; };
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
static int is(const char *name) { return !strcmp(getenv("SCENARIO"), name); }
static int device(const char *path)
{
	assert(!strcmp(path, "/dev/dri/card0") && ++opened == 1);
	return 9;
}

static void picture(int n)
{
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
	assert(fd == 9);
	switch (req) {
	case DRM_IOCTL_VERSION:
		strcpy(((struct drm_version *)arg)->name, "msm_drm");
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
		p->count_encoders = p->count_modes = p->connection = p->encoder_id = 1;
		if (p->modes_ptr)
			*(struct drm_mode_modeinfo *)p->modes_ptr =
				(struct drm_mode_modeinfo){ .hdisplay = 64, .vdisplay = 400 };
		break;
	}
	case DRM_IOCTL_MODE_GETENCODER:
		((struct drm_mode_get_encoder *)arg)->possible_crtcs = 1;
		break;
	case DRM_IOCTL_MODE_CREATE_DUMB: {
		struct drm_mode_create_dumb *p = arg;
		assert(allocated < 2);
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
		assert(++modeset == 1 && allocated == 2 && ((struct drm_mode_crtc *)arg)->fb_id == 1);
		picture(0);
		break;
	case DRM_IOCTL_WAIT_VBLANK:
		assert(modeset && flips == (snapshots + 1) / 2 * 240);
		if (++snapshots == 3 && is("rollback"))
			sequence--;
		((union drm_wait_vblank *)arg)->reply.sequence = sequence;
		break;
	case DRM_IOCTL_MODE_PAGE_FLIP: {
		struct drm_mode_crtc_page_flip *p = arg;
		assert(snapshots == (flips < 240 ? 1 : 3));
		picture(flips);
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
	if ((flips == 77 && is("forward-timeout")) || (flips == 241 && is("reverse-timeout")))
		return 0;
	p->revents = POLLIN;
	us += flips == 241 && is("late-event") ? 2100000 : 10000;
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
	if ((is("bad-forward") && flips == 89) || (is("bad-reverse") && flips == 411))
		e.sequence--;
	memcpy(dest, &e, sizeof(e));
	return sizeof(e);
}
static int command_pending(sigset_t *p)
{
	if (is("early"))
		return sigemptyset(p) || sigaddset(p, SIGUSR1);
	return sigpending(p);
}
static int wait_command(const sigset_t *set, const struct timespec *ts)
{
	assert(sigismember(set, SIGUSR1) && snapshots == 2 && flips == 240);
	picture(240);
	assert(ts->tv_sec == 180 - 30 * waiting && !ts->tv_nsec);
	waiting++;
#ifdef __linux__
	if (is("live"))
		return sigtimedwait(set, NULL, ts);
#endif
	if (is("timeout")) {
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
static void held(void)
{
	assert(opened == 1 && allocated == 2 && modeset == 1);
	assert(flips == (is("single") ? 240 : 480));
	assert(snapshots == (is("single") ? 2 : 4));
	assert(waiting == (is("single") ? 0 : is("interrupt") ? 2 : 1));
	picture(flips);
	exit(0);
}

#define ioctl control
#define open(path, flags) device(path)
#define close(fd) abort()
#define write(fd, data, size) (-1)
#define read(fd, data, size) event(data)
#define poll(fd, nfds, ms) event_ready(fd, ms)
#define mmap(addr, size, prot, flags, fd, offset) ((void *)image[offset])
#define MAP_FAILED ((void *)-1)
#define clock_gettime(clock, p) do { (p)->tv_sec = us / 1000000; (p)->tv_nsec = (us % 1000000) * 1000; } while (0)
#define sleep(seconds) (us += 1000000 * (seconds))
#define pause() held()
#undef sigpending
#define sigpending(p) command_pending(p)
#define sigtimedwait(p, info, ts) wait_command(p, ts)
#define ssize_t intptr_t
#include "kmstest.inc"
