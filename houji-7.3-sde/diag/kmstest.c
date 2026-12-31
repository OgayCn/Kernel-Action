// SPDX-License-Identifier: GPL-2.0-only
/*
 * First light for the vendor display driver: set a mode, show colour bars and
 * flip between two pictures. Plain DRM ioctls, no library, no GPU.
 *
 * Every step is printed before it runs. "KMS-TEST: PASSED" needs the mode to
 * be set, every flip to complete with an event and the vblank counter to move.
 * The process then stays, as closing the device would turn the panel off.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <drm/drm_fourcc.h>

#define FLIPS 240

static int kmsg = -1, step;

static void say(const char *fmt, ...)
{
	char b[300] = "<0>KMS-TEST: ";
	va_list a;
	int n = strlen(b);

	va_start(a, fmt);
	n += vsnprintf(b + n, sizeof(b) - n - 1, fmt, a);
	va_end(a);
	if (n > (int)sizeof(b) - 2)
		n = sizeof(b) - 2;
	b[n++] = '\n';
	/* Level 0 also reaches the log that survives a reset */
	if (kmsg >= 0 && write(kmsg, b, n) < 0)
		kmsg = -1;
	fwrite(b + 3, 1, n - 3, stdout);
	fflush(stdout);
}

static int run(int fd, unsigned long req, void *arg, const char *what)
{
	int r;

	say("%d %s", ++step, what);
	do
		r = ioctl(fd, req, arg);
	while (r < 0 && (errno == EINTR || errno == EAGAIN));
	if (r < 0) {
		say("%d %s FAILED: %s", step, what, strerror(errno));
		exit(1);
	}
	return r;
}

static double now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec + t.tv_nsec / 1e9;
}

struct buf {
	uint32_t fb, pitch;
	uint64_t size;
	uint8_t *p;
};

static void make_buffer(int fd, struct buf *b, uint32_t w, uint32_t h)
{
	struct drm_mode_create_dumb c = { .width = w, .height = h, .bpp = 32 };
	struct drm_mode_map_dumb m = { 0 };
	struct drm_mode_fb_cmd2 f = { .width = w, .height = h, .pixel_format = DRM_FORMAT_XRGB8888 };

	run(fd, DRM_IOCTL_MODE_CREATE_DUMB, &c, "allocate a picture");
	b->pitch = c.pitch;
	b->size = c.size;
	f.handles[0] = c.handle;
	f.pitches[0] = c.pitch;
	run(fd, DRM_IOCTL_MODE_ADDFB2, &f, "make it a framebuffer");
	b->fb = f.fb_id;
	m.handle = c.handle;
	run(fd, DRM_IOCTL_MODE_MAP_DUMB, &m, "map it");
	b->p = mmap(NULL, c.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, m.offset);
	if (b->p == MAP_FAILED) {
		say("mmap FAILED: %s", strerror(errno));
		exit(1);
	}
}

/* Eight vertical bars, a white frame at the very edge, a white line at @line. */
static void paint(struct buf *b, uint32_t w, uint32_t h, uint32_t line)
{
	static const uint32_t bar[8] = { 0xffffff, 0xffff00, 0x00ffff, 0x00ff00,
					 0xff00ff, 0xff0000, 0x0000ff, 0x202020 };
	uint32_t x, y;

	for (y = 0; y < h; y++) {
		uint32_t *d = (uint32_t *)(b->p + (size_t)y * b->pitch);
		int edge = y < 8 || y >= h - 8 || (y >= line && y < line + 24);

		for (x = 0; x < w; x++)
			d[x] = edge || x < 8 || x >= w - 8 ? 0xffffff : bar[x * 8 / w];
	}
}

int main(void)
{
	struct drm_mode_card_res res = { 0 };
	struct drm_mode_get_connector con;
	struct drm_mode_get_encoder enc = { 0 };
	struct drm_mode_crtc set = { 0 };
	struct drm_mode_modeinfo *modes = NULL, mode;
	uint32_t cons[16], crtcs[16], encs[16], encoders[8], best, i, j;
	struct buf b[2];
	union drm_wait_vblank v0 = { 0 }, v1 = { 0 };
	int fd = -1, n, done = 0, moved;
	double t0, t, limit;
	char name[64], path[32];

	/* Under QEMU stdout and printk share the same emulated serial port.
	 * Sending each line twice can split the shell's exit-status record.
	 * Keep both the report and persistent kernel logging on the phone.
	 */
	if (!getenv("HOUJI_QEMU_STDOUT_ONLY"))
		kmsg = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
	for (n = 0; n < 8 && fd < 0; n++) {
		struct drm_version v = { .name = name, .name_len = sizeof(name) - 1 };

		snprintf(path, sizeof(path), "/dev/dri/card%d", n);
		fd = open(path, O_RDWR | O_CLOEXEC);
		if (fd < 0)
			continue;
		memset(name, 0, sizeof(name));
		if (ioctl(fd, DRM_IOCTL_VERSION, &v) || strcmp(name, "msm_drm")) {
			say("%s is \"%s\", not the vendor driver", path, name);
			close(fd);
			fd = -1;
		}
	}
	if (fd < 0) {
		say("no msm_drm device FAILED");
		return 1;
	}
	say("%s is msm_drm", path);

	res.connector_id_ptr = (uintptr_t)cons;
	res.crtc_id_ptr = (uintptr_t)crtcs;
	res.encoder_id_ptr = (uintptr_t)encs;
	res.count_connectors = res.count_crtcs = res.count_encoders = 16;
	run(fd, DRM_IOCTL_MODE_GETRESOURCES, &res, "list the outputs");
	if (res.count_connectors > 16 || res.count_crtcs > 16 || !res.count_crtcs) {
		say("%u outputs, %u controllers FAILED", res.count_connectors, res.count_crtcs);
		return 1;
	}

	for (i = 0; i < res.count_connectors; i++) {
		memset(&con, 0, sizeof(con));
		con.connector_id = cons[i];
		run(fd, DRM_IOCTL_MODE_GETCONNECTOR, &con, "ask an output for its modes");
		say("output %u type %u status %u modes %u encoders %u", con.connector_id,
		    con.connector_type, con.connection, con.count_modes, con.count_encoders);
		if (con.connector_type != DRM_MODE_CONNECTOR_DSI || con.connection != 1 || !con.count_modes)
			continue;
		n = con.count_modes;
		modes = calloc(n, sizeof(*modes));
		if (!modes)
			return 1;
		memset(&con, 0, sizeof(con));
		con.connector_id = cons[i];
		con.modes_ptr = (uintptr_t)modes;
		con.count_modes = n;
		con.encoders_ptr = (uintptr_t)encoders;
		con.count_encoders = 8;
		run(fd, DRM_IOCTL_MODE_GETCONNECTOR, &con, "read the modes");
		if (con.count_modes > (uint32_t)n)
			con.count_modes = n;
		break;
	}
	if (!modes || !con.count_modes || !con.count_encoders || con.count_encoders > 8) {
		say("no connected DSI panel FAILED");
		return 1;
	}
	for (best = 0, j = 0; j < con.count_modes; j++) {
		say("mode %u: %s %ux%u %u Hz clock %u type 0x%x", j, modes[j].name, modes[j].hdisplay,
		    modes[j].vdisplay, modes[j].vrefresh, modes[j].clock, modes[j].type);
		if (modes[j].type & DRM_MODE_TYPE_PREFERRED && !(modes[best].type & DRM_MODE_TYPE_PREFERRED))
			best = j;
	}
	mode = modes[best];
	say("using mode %u", best);

	enc.encoder_id = con.encoder_id ? con.encoder_id : encoders[0];
	run(fd, DRM_IOCTL_MODE_GETENCODER, &enc, "ask which controller fits");
	for (i = 0; i < res.count_crtcs && !(enc.possible_crtcs & 1u << i); i++)
		;
	if (i == res.count_crtcs) {
		say("no controller fits FAILED");
		return 1;
	}

	for (j = 0; j < 2; j++) {
		make_buffer(fd, &b[j], mode.hdisplay, mode.vdisplay);
		paint(&b[j], mode.hdisplay, mode.vdisplay, 100 + j * 100);
	}

	set.crtc_id = crtcs[i];
	set.fb_id = b[0].fb;
	set.set_connectors_ptr = (uintptr_t)&con.connector_id;
	set.count_connectors = 1;
	set.mode = mode;
	set.mode_valid = 1;
	run(fd, DRM_IOCTL_MODE_SETCRTC, &set, "turn the panel on");
	say("SETCRTC returned, panel output still needs visual confirmation");
	sleep(3);

	v0.request.type = _DRM_VBLANK_RELATIVE | (i << _DRM_VBLANK_HIGH_CRTC_SHIFT);
	run(fd, DRM_IOCTL_WAIT_VBLANK, &v0, "read the vblank counter");
	say("%d flip %d times", ++step, FLIPS);
	t0 = now();
	for (n = 0; n < FLIPS; n++) {
		struct drm_mode_crtc_page_flip f = { .crtc_id = set.crtc_id, .flags = DRM_MODE_PAGE_FLIP_EVENT, .user_data = n + 1 };
		struct pollfd p = { .fd = fd, .events = POLLIN };
		char ev[256];
		ssize_t r, o;
		int flipped = 0;

		f.fb_id = b[(n + 1) & 1].fb;
		paint(&b[(n + 1) & 1], mode.hdisplay, mode.vdisplay, 60 + n * (mode.vdisplay - 160) / FLIPS);
		limit = now() + 2;
		if (ioctl(fd, DRM_IOCTL_MODE_PAGE_FLIP, &f)) {
			say("flip %d FAILED: %s", n, strerror(errno));
			return 1;
		}
		while (!flipped) {
			int left = (limit - now()) * 1000;

			if (left <= 0 || poll(&p, 1, left) != 1) {
				say("flip %d FAILED: no event within 2 s", n);
				return 1;
			}
			r = read(fd, ev, sizeof(ev));
			if (r < (ssize_t)sizeof(struct drm_event)) {
				say("flip %d FAILED: reading the event: %s", n, r < 0 ? strerror(errno) : "too short");
				return 1;
			}
			for (o = 0; o + (ssize_t)sizeof(struct drm_event) <= r;) {
				struct drm_event *e = (struct drm_event *)(ev + o);

				struct drm_event_vblank *q = (struct drm_event_vblank *)e;

				if (e->length < sizeof(*e) || o + (ssize_t)e->length > r)
					break;
				/* Only the flip just asked for, on this controller */
				if (e->type == DRM_EVENT_FLIP_COMPLETE && e->length >= sizeof(*q) &&
				    q->user_data == (uint64_t)n + 1 && q->crtc_id == set.crtc_id)
					flipped = 1;
				o += e->length;
			}
		}
		if (now() > limit) {
			say("flip %d FAILED: took longer than 2 s", n);
			return 1;
		}
		done++;
		if (n < 3 || n % 60 == 59)
			say("flip %d done after %.2f s", n + 1, now() - t0);
	}
	t = now() - t0;
	v1.request.type = _DRM_VBLANK_RELATIVE | (i << _DRM_VBLANK_HIGH_CRTC_SHIFT);
	run(fd, DRM_IOCTL_WAIT_VBLANK, &v1, "read the vblank counter again");
	moved = (int32_t)(v1.reply.sequence - v0.reply.sequence);
	say("%d flips in %.2f s, vblank counter moved by %d", done, t, moved);
	/* One vblank per flip at least, and no more than the fastest mode allows */
	if (moved < FLIPS || moved > (t + 1) * 150) {
		say("the vblank counter does not fit FAILED");
		return 1;
	}
	/* The driver may run on a timer when the panel is silent: only eyes can tell */
	say("PASSED: the driver works, please check by eye that the panel is lit");
	for (;;)
		pause();
}
