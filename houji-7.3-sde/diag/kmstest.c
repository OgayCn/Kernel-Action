// SPDX-License-Identifier: GPL-2.0-only
/*
 * First light for the vendor display driver: set a mode, show colour bars and
 * flip between two pictures. Plain DRM ioctls, no library, no GPU.
 *
 * Every step is printed before it runs. "KMS-TEST: PASSED" needs the mode to
 * be set, every flip to complete and DRM sequence numbers and times to advance.
 * The process then stays, as closing the device would turn the panel off.
 * --coexist holds the first image while a separate KGSL check runs. SIGUSR1
 * from its supervisor requests a reverse pass with the same CRTC and buffers.
 * SIGUSR2 instead ends the check with a failure and keeps the last frame.
 * --dmabuf imports two ordinary qcom,system allocations via DRM PRIME. This
 * exercises cached CPU writes and scanout, without opening a GPU device.
 * --coexist-prime holds those same two imports across both CPU-drawn passes.
 * --coexist-fences adds one explicitly authorized SDE release/retire pass.
 */
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <poll.h>
#include <signal.h>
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

/* The CI executable cannot select a phone panel, even via command-line
 * options. The ordinary executable still accepts only the vendor DSI card.
 */
#ifdef HOUJI_TEST_VKMS
#define TEST_DRIVER "vkms"
#define TEST_CONNECTOR DRM_MODE_CONNECTOR_VIRTUAL
#else
#define TEST_DRIVER "msm_drm"
#define TEST_CONNECTOR DRM_MODE_CONNECTOR_DSI
#endif

#define FLIPS 240
#define LINE_HEIGHT 24U
#define CADENCE_FAILED 3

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
	uint32_t fb, pitch, line;
	uint64_t size;
	uint8_t *p;
	int dma_fd;
	uint32_t gem;
};

static void make_buffer(int fd, struct buf *b, uint32_t w, uint32_t h)
{
	struct drm_mode_create_dumb c = { .width = w, .height = h, .bpp = 32 };
	struct drm_mode_map_dumb m = { 0 };
	struct drm_mode_fb_cmd2 f = { .width = w, .height = h, .pixel_format = DRM_FORMAT_XRGB8888 };

	run(fd, DRM_IOCTL_MODE_CREATE_DUMB, &c, "allocate a picture");
	if (c.pitch < w * 4 || c.size < (uint64_t)c.pitch * h) {
		say("invalid framebuffer pitch or size FAILED");
		exit(1);
	}
	b->dma_fd = -1;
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

/* Two immutable source rows. XR24 pixels are B, G, R, X in memory. */
static void make_rows(uint32_t *rows, uint32_t w)
{
	static const uint32_t bar[8] = { 0xffffff, 0xffff00, 0x00ffff, 0x00ff00,
					 0xff00ff, 0xff0000, 0x0000ff, 0x202020 };
	uint32_t x;

	for (x = 0; x < w; x++) {
		rows[x] = x < 8 || x >= w - 8 ? 0xffffff : bar[x * 8 / w];
		rows[w + x] = 0xffffff;
	}
}

static void background(struct buf *b, const uint32_t *rows, uint32_t w, uint32_t h)
{
	uint32_t y;

	for (y = 0; y < h; y++) {
		const uint32_t *src = y < 8 || y >= h - 8 ? rows + w : rows;

		memcpy(b->p + (size_t)y * b->pitch, src, w * sizeof(*src));
	}
	b->line = 0;
}

/* Each back buffer contains its own old marker, usually two flips ago. */
static void move_line(struct buf *b, const uint32_t *rows, uint32_t w, uint32_t h,
		      uint32_t frame)
{
	uint32_t line = 60 + frame * (h - 160) / FLIPS;
	uint32_t old = b->line, y;

	if (old)
		for (y = old; y < old + LINE_HEIGHT; y++)
			if (y < line || y >= line + LINE_HEIGHT)
				memcpy(b->p + (size_t)y * b->pitch, rows, w * sizeof(*rows));
	for (y = line; y < line + LINE_HEIGHT; y++)
		if (!old || y < old || y >= old + LINE_HEIGHT)
			memcpy(b->p + (size_t)y * b->pitch, rows + w, w * sizeof(*rows));
	b->line = line;
}

/* run() exits on ioctl failures. Keep the ownership record alive until
 * atexit() runs, including a partial second import or a failed SETCRTC.
 */
static struct {
	int drm, heap;
	struct buf pair[2];
	uint32_t *rows;
} imports = {
	.drm = -1, .heap = -1,
	.pair = { { .dma_fd = -1, .p = MAP_FAILED }, { .dma_fd = -1, .p = MAP_FAILED } },
};

static int finish_imports(void)
{
	int failed = 0;

	if (imports.drm < 0)
		return 0;
	for (int j = 1; j >= 0; j--) {
		struct buf *b = &imports.pair[j];
		struct drm_gem_close gem = { .handle = b->gem };

		if (b->fb && ioctl(imports.drm, DRM_IOCTL_MODE_RMFB, &b->fb) < 0) {
			say("DMABUF remove framebuffer FAILED: %s", strerror(errno));
			failed = 1;
		}
		if (b->gem && ioctl(imports.drm, DRM_IOCTL_GEM_CLOSE, &gem) < 0) {
			say("DMABUF close handle FAILED: %s", strerror(errno));
			failed = 1;
		}
		if (b->p != MAP_FAILED && munmap(b->p, b->size) < 0) {
			say("DMABUF unmap FAILED: %s", strerror(errno));
			failed = 1;
		}
		if (b->dma_fd >= 0 && close(b->dma_fd) < 0)
			failed = 1;
	}
	if (imports.heap >= 0 && close(imports.heap) < 0)
		failed = 1;
	if (close(imports.drm) < 0)
		failed = 1;
	imports.drm = -1;
	free(imports.rows);
	return failed;
}

static void release_imports(void)
{
	finish_imports();
}

/* SYNC handles CPU cache ownership. The previous flip event, not SYNC,
 * tells us when it is safe to write the back buffer again.
 */
static int sync_write(const struct buf *b, int end)
{
	struct dma_buf_sync sync = {
		.flags = DMA_BUF_SYNC_WRITE | (end ? DMA_BUF_SYNC_END : DMA_BUF_SYNC_START),
	};
	double deadline;

	if (b->dma_fd < 0)
		return 0;
	deadline = now() + 2;
	while (ioctl(b->dma_fd, DMA_BUF_IOCTL_SYNC, &sync) < 0) {
		if ((errno == EINTR || errno == EAGAIN) && now() < deadline)
			continue;
		say("DMABUF SYNC %s FAILED: %s", end ? "END" : "START", strerror(errno));
		return 1;
	}
	return 0;
}

static int import_pictures(uint32_t w, uint32_t h, const uint32_t *rows)
{
	long page = sysconf(_SC_PAGESIZE);
	uint32_t pitch = w * 4;
	uint64_t bytes = (uint64_t)pitch * h;

	if (w != 1200 || h != 2670 || page <= 0 || (page & (page - 1))) {
		say("DMABUF expected 1200x2670 and valid page size FAILED");
		return 1;
	}
	bytes = (bytes + page - 1) & ~((uint64_t)page - 1);
	say("DMABUF CPU writes to qcom,system, linear XR24 %ux%u pitch=%u bytes=%" PRIu64,
	    w, h, pitch, bytes);
	imports.heap = open("/dev/dma_heap/qcom,system", O_RDONLY | O_CLOEXEC);
	if (imports.heap < 0) {
		say("DMABUF open qcom,system FAILED: %s", strerror(errno));
		return 1;
	}
	for (int j = 0; j < 2; j++) {
		struct buf *b = &imports.pair[j];
		struct dma_heap_allocation_data a = { .len = bytes, .fd_flags = O_RDWR | O_CLOEXEC };
		struct drm_prime_handle prime = { 0 };
		struct drm_mode_fb_cmd2 fb = {
			.width = w, .height = h, .pixel_format = DRM_FORMAT_XRGB8888,
			.pitches = { pitch },
		};

		run(imports.heap, DMA_HEAP_IOCTL_ALLOC, &a, "DMABUF allocate");
		if (a.fd > INT32_MAX || (j && (int)a.fd == imports.pair[0].dma_fd)) {
			say("DMABUF invalid or repeated allocation fd FAILED");
			return 1;
		}
		b->dma_fd = a.fd;
		b->pitch = pitch;
		b->size = bytes;
		b->p = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, b->dma_fd, 0);
		if (b->p == MAP_FAILED) {
			say("DMABUF mmap FAILED: %s", strerror(errno));
			return 1;
		}
		if (sync_write(b, 0))
			return 1;
		background(b, rows, w, h);
		if (!j)
			move_line(b, rows, w, h, 0);
		if (sync_write(b, 1))
			return 1;

		prime.fd = b->dma_fd;
		run(imports.drm, DRM_IOCTL_PRIME_FD_TO_HANDLE, &prime, "DMABUF import PRIME");
		if (!prime.handle || (j && prime.handle == imports.pair[0].gem)) {
			say("DMABUF invalid or repeated PRIME handle FAILED");
			return 1;
		}
		b->gem = fb.handles[0] = prime.handle;
		run(imports.drm, DRM_IOCTL_MODE_ADDFB2, &fb, "DMABUF add linear framebuffer");
		if (!fb.fb_id || (j && fb.fb_id == imports.pair[0].fb)) {
			say("DMABUF invalid or repeated framebuffer FAILED");
			return 1;
		}
		b->fb = fb.fb_id;
	}
	if (close(imports.heap) < 0) {
		imports.heap = -1;
		say("DMABUF close heap FAILED: %s", strerror(errno));
		return 1;
	}
	imports.heap = -1;
	return 0;
}

/* This client only ever has one flip in flight. Ignore other DRM event types. */
static int completion(const char *data, size_t len, const struct drm_mode_crtc_page_flip *f,
		      struct drm_event_vblank *out)
{
	int found = 0;

	while (len) {
		struct drm_event e;

		if (len < sizeof(e))
			return -1;
		memcpy(&e, data, sizeof(e));
		if (e.length < sizeof(e) || e.length > len)
			return -1;
		if (e.type == DRM_EVENT_FLIP_COMPLETE) {
			if (found || e.length < sizeof(*out))
				return -1;
			memcpy(out, data, sizeof(*out));
			if (out->user_data != f->user_data || out->crtc_id != f->crtc_id ||
			    out->tv_usec >= 1000000)
				return -1;
			found = 1;
		}
		data += e.length;
		len -= e.length;
	}
	return found;
}

static int compare_us(const void *a, const void *b)
{
	uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;

	return (x > y) - (x < y);
}

/* Use the DRM event times, not when poll() happened to wake this process.
 * A sequence gap counts vblanks between updates, not physical panel drops.
 */
static int cadence(const struct drm_event_vblank *events, uint32_t start, uint32_t end)
{
	uint64_t dt[FLIPS - 1], last = 0, extra = 0, total = 0;
	uint32_t gaps[5] = { 0 }, back = 0, outside = 0, bad_time = 0, count = 0, i;

	for (i = 0; i < FLIPS; i++) {
		const struct drm_event_vblank *q = &events[i];
		uint64_t us = (uint64_t)q->tv_sec * 1000000 + q->tv_usec;

		/* Unsigned subtraction also handles one 32-bit sequence wrap. */
		if (q->sequence - start > end - start)
			outside++;
		if (i) {
			uint32_t d = q->sequence - events[i - 1].sequence;

			if (d > INT32_MAX)
				back++;
			else {
				gaps[d < 4 ? d : 4]++;
				if (d)
					extra += d - 1;
			}
			if (us > last && last) {
				total += us - last;
				dt[count++] = us - last;
			}
		}
		if (!us || us <= last)
			bad_time++;
		last = us;
	}
	say("DRM sequence first=%u last=%u delta 0=%u 1=%u 2=%u 3=%u 4+=%u "
	    "back=%u outside=%u extra_vblanks=%" PRIu64,
	    events[0].sequence, events[FLIPS - 1].sequence, gaps[0], gaps[1], gaps[2],
	    gaps[3], gaps[4], back, outside, extra);
	if (count) {
		qsort(dt, count, sizeof(*dt), compare_us);
		say("DRM intervals us n=%u mean=%.1f min=%" PRIu64 " p50=%" PRIu64 " p95=%" PRIu64
		    " max=%" PRIu64 " bad_time=%u", count, (double)total / count,
		    dt[0], dt[(count - 1) / 2],
		    dt[(count * 95 - 1) / 100], dt[count - 1], bad_time);
	} else {
		say("DRM intervals unavailable, bad_time=%u", bad_time);
	}
	return !gaps[0] && !back && !outside && !bad_time;
}

/* Compare event metadata with userspace receipt times. The latter include
 * drawing and scheduling delays and cannot establish panel refresh times.
 * Reuse the two existing snapshots. Extra queries could re-enable counting.
 */
static void receipts(const struct drm_event_vblank *events, const double *received,
		     uint32_t start, uint32_t end)
{
	uint64_t gap[FLIPS - 1];
	unsigned int first = 0, last = 0, same = 0, i;

	for (i = 1; i < FLIPS; i++) {
		const struct drm_event_vblank *a = &events[i - 1], *b = &events[i];

		gap[i - 1] = (uint64_t)((received[i] - received[i - 1]) * 1e6 + 0.5);
		if (a->sequence != b->sequence) {
			if (!first)
				first = i + 1;
			last = i + 1;
		} else if (a->tv_sec == b->tv_sec && a->tv_usec == b->tv_usec)
			same++;
	}
	qsort(gap, FLIPS - 1, sizeof(*gap), compare_us);
	say("event counters start=%u end=%u first_change_flip=%u last_change_flip=%u "
	    "same_seq_time=%u receipt_us n=%d min=%" PRIu64 " p50=%" PRIu64
	    " p95=%" PRIu64 " max=%" PRIu64, start, end, first, last, same, FLIPS - 1,
	    gap[0], gap[(FLIPS - 2) / 2], gap[((FLIPS - 1) * 95 - 1) / 100], gap[FLIPS - 2]);
}

#ifdef HOUJI_KMS_ATOMIC
#include "kms-atomic.h"
#endif
#ifdef HOUJI_KMS_PRIVATE
#if !defined(HOUJI_KMS_ATOMIC) || defined(HOUJI_TEST_VKMS)
#error Private fences require the N3 atomic diagnostic
#endif
#include "kms-private.h"
#include "kms-private-round.h"
#endif

static int flip_round(int fd, uint32_t i, const struct drm_mode_crtc *set, struct buf b[2],
		      const uint32_t *rows, int reverse, struct drm_event_vblank *last,
		      uint32_t *last_counter)
{
	struct drm_event_vblank events[FLIPS];
	double received[FLIPS];
	union drm_wait_vblank v0 = { 0 }, v1 = { 0 };
	int n, moved, done = 0;
	double t0, t, limit, draw_total = 0, draw_max = 0;

	v0.request.type = _DRM_VBLANK_RELATIVE | (i << _DRM_VBLANK_HIGH_CRTC_SHIFT);
	run(fd, DRM_IOCTL_WAIT_VBLANK, &v0, "read the vblank counter");
	/* The read following the final flip may already be ahead of its event. */
	if (reverse && (v0.reply.sequence - *last_counter > INT32_MAX ||
			v0.reply.sequence - last->sequence > INT32_MAX)) {
		say("vblank counter moved backwards between passes FAILED");
		return 1;
	}
	say("%d flip %d times", ++step, FLIPS);
	t0 = now();
	for (n = 0; n < FLIPS; n++) {
		/* Never accept a late completion from the previous pass. */
		struct drm_mode_crtc_page_flip f = {
			.crtc_id = set->crtc_id, .flags = DRM_MODE_PAGE_FLIP_EVENT,
			.user_data = (reverse ? FLIPS : 0) + n + 1,
		};
		struct pollfd p = { .fd = fd, .events = POLLIN };
		struct buf *back = &b[f.user_data & 1];
		char ev[256];
		ssize_t r;
		int flipped = 0;
		double draw = now();

		f.fb_id = back->fb;
		if (sync_write(back, 0))
			return 1;
		move_line(back, rows, set->mode.hdisplay, set->mode.vdisplay,
			  reverse ? FLIPS - n - 1 : n + 1);
		if (sync_write(back, 1))
			return 1;
		draw = now() - draw;
		draw_total += draw;
		if (draw > draw_max)
			draw_max = draw;
		limit = now() + 2;
#ifdef HOUJI_KMS_ATOMIC
		int commit_rc = atomic_update(fd, &f, limit);
		if (commit_rc)
			return commit_rc;
#else
		if (ioctl(fd, DRM_IOCTL_MODE_PAGE_FLIP, &f)) {
			say("flip %d FAILED: %s", n, strerror(errno));
			return 1;
		}
#endif
		while (!flipped) {
			int left = (limit - now()) * 1000;

			int ready = left > 0 ? poll(&p, 1, left) : 0;

			if (ready < 0 && errno == EINTR)
				continue;
			if (ready != 1 || !(p.revents & POLLIN)) {
				say("flip %d FAILED: no event within 2 s", n);
				return ready == 0 ? 124 : 1;
			}
			r = read(fd, ev, sizeof(ev));
			if (r < 0 && (errno == EINTR || errno == EAGAIN))
				continue;
			if (r < (ssize_t)sizeof(struct drm_event)) {
				say("flip %d FAILED: reading the event: %s", n, r < 0 ? strerror(errno) : "too short");
				return 1;
			}
			flipped = completion(ev, (size_t)r, &f, &events[n]);
			if (flipped < 0) {
				say("flip %d FAILED: malformed or unexpected DRM completion", n);
				return 1;
			}
		}
		received[n] = now();
		if (received[n] > limit) {
			say("flip %d FAILED: took longer than 2 s", n);
			return 124;
		}
#ifdef HOUJI_KMS_ATOMIC
		/* drm_vblank.c passes one timestamp to the event and its fence. */
		if (screen.signaled_ns / 1000 != (uint64_t)events[n].tv_sec * 1000000 + events[n].tv_usec) {
			say("ATOMIC flip %d fence/event time mismatch FAILED", n + 1);
			return 1;
		}
#endif
		done++;
		if (n < 3 || n % 60 == 59)
			say("flip %d done after %.2f s", n + 1, now() - t0);
	}
	t = now() - t0;
	v1.request.type = _DRM_VBLANK_RELATIVE | (i << _DRM_VBLANK_HIGH_CRTC_SHIFT);
	run(fd, DRM_IOCTL_WAIT_VBLANK, &v1, "read the vblank counter again");
	moved = (int32_t)(v1.reply.sequence - v0.reply.sequence);
	say("%d flips in %.2f s, vblank counter moved by %d", done, t, moved);
	say("marker row update us mean=%.1f max=%.1f final_y=%u height=%u",
	    draw_total * 1e6 / done, draw_max * 1e6, b[reverse ? 0 : FLIPS & 1].line, LINE_HEIGHT);
	receipts(events, received, v0.reply.sequence, v1.reply.sequence);
	if (!cadence(events, v0.reply.sequence, v1.reply.sequence)) {
		say("DRM sequence or timestamp check FAILED");
		return CADENCE_FAILED;
	}
	/* One vblank per flip at least, and no more than the fastest mode allows */
	if (moved < FLIPS || moved > (t + 1) * 150) {
		say("the vblank counter does not fit FAILED");
		return CADENCE_FAILED;
	}
	if (reverse && (events[0].sequence == last->sequence ||
			events[0].sequence - last->sequence > INT32_MAX ||
			events[0].tv_sec < last->tv_sec ||
			(events[0].tv_sec == last->tv_sec && events[0].tv_usec <= last->tv_usec))) {
		say("DRM sequence or timestamp did not advance between passes FAILED");
		return 1;
	}
#ifdef HOUJI_KMS_ATOMIC
	say("ATOMIC verified commits=%u sync_files=%u matching_events=%d",
	    screen.commits, screen.sync_ok, (reverse + 1) * done);
#endif
	*last = events[FLIPS - 1];
	*last_counter = v1.reply.sequence;
	return 0;
}

/* No automatic continuation. Without the command, keep displaying the
 * last completed frame until the deadline, even if KGSL exits early.
 */
static int wait_for_gpu(const sigset_t *command)
{
	sigset_t pending;
	double end;

	if (sigpending(&pending) || sigismember(&pending, SIGUSR1) != 0 ||
	    sigismember(&pending, SIGUSR2) != 0) {
		say("COEXIST unexpected pending signal or sigpending FAILED");
		return 1;
	}
	say("COEXIST READY");
	end = now() + 180;
	for (;;) {
		double left = end - now();
		struct timespec timeout;
		int sig;

		if (left <= 0)
			break;
		timeout.tv_sec = (time_t)left;
		timeout.tv_nsec = (long)((left - timeout.tv_sec) * 1000000000);
		sig = sigtimedwait(command, NULL, &timeout);
		if (sig == SIGUSR2 || (sig == SIGUSR1 && (sigpending(&pending) ||
							 sigismember(&pending, SIGUSR2) != 0))) {
			/* The supervisor is exporting a failure report. No more
			 * flips or delayed RMFB on the shared display. */
			say("COEXIST HOLD after supervisor FAILED");
			for (;;)
				pause();
		}
		if (sig == SIGUSR1) {
			if (now() >= end)
				break;
			return 0;
		}
		if (errno == EINTR)
			continue;
		if (errno == EAGAIN)
			break;
		say("COEXIST signal wait FAILED: %s", strerror(errno));
		return 1;
	}
	say("COEXIST WAIT TIMEOUT");
	return 124;
}

int main(int argc, char **argv)
{
	struct drm_mode_card_res res = { 0 };
	struct drm_mode_get_connector con;
	struct drm_mode_get_encoder enc = { 0 };
	struct drm_mode_crtc set = { 0 };
	struct drm_mode_modeinfo *modes = NULL, mode;
	uint32_t cons[16], crtcs[16], encs[16], encoders[8], i, j;
	struct buf local[2], *b = local;
	uint32_t *rows;
	struct drm_event_vblank last = { 0 };
	uint32_t last_counter = 0;
	sigset_t command;
	int coexist_prime = argc == 2 && !strcmp(argv[1], "--coexist-prime");
#ifdef HOUJI_KMS_PRIVATE
	int private = argc == 2 && !strcmp(argv[1], "--coexist-fences");
	coexist_prime |= private;
#endif
#ifndef HOUJI_TEST_VKMS
	int hold = argc == 2 && !strcmp(argv[1], "--hold-on-cadence-failure");
#endif
	int coexist = coexist_prime || (argc == 2 && !strcmp(argv[1], "--coexist"));
	int dmabuf = coexist_prime || (argc == 2 && !strcmp(argv[1], "--dmabuf"));
	int fd = -1, n, rc;
	char name[64], path[32];

#ifdef HOUJI_TEST_VKMS
	if (!dmabuf || coexist) {
		say("usage: kmstest --dmabuf (VKMS CI only)");
		return 2;
	}
#else
	if (argc != 1 && !coexist && !dmabuf && !hold) {
		say("usage: kmstest [--coexist|--dmabuf|--coexist-prime|--hold-on-cadence-failure]");
		return 2;
	}
#endif
	/* Block before touching DRM. A command immediately after READY must
	 * stay pending until sigtimedwait(), not terminate the process.
	 */
	if (coexist && (sigemptyset(&command) || sigaddset(&command, SIGUSR1) ||
			sigaddset(&command, SIGUSR2) ||
			sigprocmask(SIG_BLOCK, &command, NULL))) {
		say("COEXIST signal setup FAILED: %s", strerror(errno));
		return 1;
	}

	/* Under QEMU stdout and printk share the same emulated serial port.
	 * Sending each line twice can split the shell's exit-status record.
	 * Keep both the report and persistent kernel logging on the phone.
	 */
#ifndef HOUJI_TEST_VKMS
	if (!getenv("HOUJI_QEMU_STDOUT_ONLY"))
		kmsg = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
#endif
	for (n = 0; n < 8 && fd < 0; n++) {
		struct drm_version v = { .name = name, .name_len = sizeof(name) - 1 };

		snprintf(path, sizeof(path), "/dev/dri/card%d", n);
		fd = open(path, O_RDWR | O_CLOEXEC);
		if (fd < 0)
			continue;
		memset(name, 0, sizeof(name));
		if (ioctl(fd, DRM_IOCTL_VERSION, &v) || strcmp(name, TEST_DRIVER)) {
#ifdef HOUJI_TEST_VKMS
			say("skipping %s, expected vkms", path);
#else
			say("%s is \"%s\", not the vendor driver", path, name);
#endif
			close(fd);
			fd = -1;
		}
	}
	if (fd < 0) {
		say("no " TEST_DRIVER " device FAILED");
		return 1;
	}
	say("%s is " TEST_DRIVER, path);
	if (dmabuf) {
		imports.drm = fd;
		if (atexit(release_imports)) {
			say("DMABUF register cleanup FAILED");
			close(fd);
			return 1;
		}
		b = imports.pair;
	}

#ifdef HOUJI_KMS_ATOMIC
	struct drm_set_client_cap cap = { .capability = DRM_CLIENT_CAP_ATOMIC, .value = 1 };
	run(fd, DRM_IOCTL_SET_CLIENT_CAP, &cap, "enable atomic KMS");
#endif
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
		if (con.connector_type != TEST_CONNECTOR || con.connection != 1 || !con.count_modes)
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
	if (!modes || !con.count_modes || !con.count_encoders || con.count_encoders > 8 ||
	    con.connector_type != TEST_CONNECTOR || con.connection != 1) {
#ifdef HOUJI_TEST_VKMS
		say("no connected virtual output FAILED");
#else
		say("no connected DSI panel FAILED");
#endif
		return 1;
	}
#ifdef HOUJI_TEST_VKMS
	/* vkms advertises standard no-EDID modes. Exercise the same 1200x2670
	 * XR24 allocation as the phone with 1280 * 2700 * 60 pixels/s.
	 */
	mode = (struct drm_mode_modeinfo) {
		.clock = 207360, .vrefresh = 60, .type = DRM_MODE_TYPE_USERDEF,
		.hdisplay = 1200, .hsync_start = 1216, .hsync_end = 1248, .htotal = 1280,
		.vdisplay = 2670, .vsync_start = 2674, .vsync_end = 2680, .vtotal = 2700,
		.flags = DRM_MODE_FLAG_PHSYNC | DRM_MODE_FLAG_NVSYNC, .name = "1200x2670",
	};
	say("VKMS Virtual 1200x2670 at 60 Hz");
#else
	uint32_t best;
	for (best = 0, j = 0; j < con.count_modes; j++) {
		say("mode %u: %s %ux%u %u Hz clock %u type 0x%x", j, modes[j].name, modes[j].hdisplay,
		    modes[j].vdisplay, modes[j].vrefresh, modes[j].clock, modes[j].type);
		if (modes[j].type & DRM_MODE_TYPE_PREFERRED && !(modes[best].type & DRM_MODE_TYPE_PREFERRED))
			best = j;
	}
	mode = modes[best];
	say("using mode %u", best);
#endif
	free(modes);

	enc.encoder_id = con.encoder_id ? con.encoder_id : encoders[0];
	run(fd, DRM_IOCTL_MODE_GETENCODER, &enc, "ask which controller fits");
	for (i = 0; i < res.count_crtcs && !(enc.possible_crtcs & 1u << i); i++)
		;
	if (i == res.count_crtcs) {
		say("no controller fits FAILED");
		return 1;
	}

	if (mode.hdisplay < 16 || mode.vdisplay <= 160) {
		say("mode too small for test picture FAILED");
		return 1;
	}
	rows = malloc(2 * mode.hdisplay * sizeof(*rows));
	if (!rows) {
		say("allocate test rows FAILED");
		return 1;
	}
	make_rows(rows, mode.hdisplay);
	if (dmabuf) {
		imports.rows = rows;
		if (import_pictures(mode.hdisplay, mode.vdisplay, rows))
			return 1;
		if (coexist_prime)
			say("PRIME two qcom,system framebuffers ready");
	} else {
		for (j = 0; j < 2; j++) {
			make_buffer(fd, &b[j], mode.hdisplay, mode.vdisplay);
			background(&b[j], rows, mode.hdisplay, mode.vdisplay);
		}
		move_line(&b[0], rows, mode.hdisplay, mode.vdisplay, 0);
	}
	say("XR24 pitch=%u,%u bars: white yellow cyan green magenta red blue dark-grey",
	    b[0].pitch, b[1].pitch);

	set.crtc_id = crtcs[i];
	set.fb_id = b[0].fb;
	set.set_connectors_ptr = (uintptr_t)&con.connector_id;
	set.count_connectors = 1;
	set.mode = mode;
	set.mode_valid = 1;
#ifdef HOUJI_KMS_ATOMIC
	if (atomic_mode(fd, i, con.connector_id, &set))
		return 1;
#ifndef HOUJI_TEST_VKMS
	sleep(3);
#endif
#elif defined(HOUJI_TEST_VKMS)
	run(fd, DRM_IOCTL_MODE_SETCRTC, &set, "set the virtual display mode");
#else
	run(fd, DRM_IOCTL_MODE_SETCRTC, &set, "turn the panel on");
	say("SETCRTC returned, panel output still needs visual confirmation");
	sleep(3);
#endif

	if (coexist)
		say("COEXIST FORWARD");
	rc = flip_round(fd, i, &set, b, rows, 0, &last, &last_counter);
	if (rc) {
#ifndef HOUJI_TEST_VKMS
		/* Only after 240 completed events. Keep DRM open for inspection
		 * without declaring success or letting the supervisor start KGSL.
		 */
		if (rc == CADENCE_FAILED && hold) {
			say("HOLD after cadence FAILED");
			for (;;)
				pause();
		}
#endif
		if (coexist)
			say("COEXIST FORWARD %s", rc == 124 ? "TIMEOUT" : "FAILED");
		return rc == 124 && (coexist || dmabuf) ? 124 : 1;
	}
	if (coexist) {
		rc = wait_for_gpu(&command);
		if (rc)
			return rc;
		say("COEXIST REVERSE");
		rc = flip_round(fd, i, &set, b, rows, 1, &last, &last_counter);
		if (rc) {
			say("COEXIST REVERSE %s", rc == 124 ? "TIMEOUT" : "FAILED");
			return rc == CADENCE_FAILED ? 1 : rc;
		}
#ifdef HOUJI_KMS_PRIVATE
		if (private) {
			rc = private_round(&command, fd, con.connector_id, &set, b, rows);
			if (rc) {
				say("PRIVATE %s", rc == 124 ? "TIMEOUT" :
					rc == 3 ? "FAILED timestamps" : "FAILED");
				/* There may be an outstanding commit. Keep both
				 * buffers and the card until the diagnostic ends. */
				for (;;)
					pause();
			}
		}
#endif
	}
	free(rows);
	imports.rows = NULL;
#ifdef HOUJI_TEST_VKMS
	if (finish_imports()) {
		say("DMABUF VKMS cleanup FAILED");
		return 1;
	}
	say("VKMS CPU writes and virtual DRM events only");
	say("DMABUF PASSED");
	return 0;
#else
	/* The driver may run on a timer when the panel is silent: only eyes can tell */
	if (dmabuf)
		say("DMABUF CPU writes and DRM events only. No GPU rendering. Check the panel by eye.");
	if (coexist)
		say("COEXIST PASSED");
	else if (dmabuf)
		say("DMABUF PASSED");
	else
		say("PASSED: DRM events only. Check panel colours and motion by eye.");
	for (;;)
		pause();
#endif
}
