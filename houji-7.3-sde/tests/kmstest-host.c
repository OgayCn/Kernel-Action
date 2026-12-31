// SPDX-License-Identifier: GPL-2.0-only
/* Portable fixtures for the fixed-width DRM event ABI and XR24 storage. */
#undef NDEBUG
#include <assert.h>
#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DRM_EVENT_FLIP_COMPLETE 2
struct drm_event { uint32_t type, length; };
struct drm_event_vblank {
	struct drm_event base;
	uint64_t user_data;
	uint32_t tv_sec, tv_usec, sequence, crtc_id;
};
struct drm_mode_crtc_page_flip {
	uint32_t crtc_id, fb_id, flags, reserved;
	uint64_t user_data;
};
_Static_assert(sizeof(struct drm_event_vblank) == 32, "DRM event ABI");
static char logbuf[1024];
static void say(const char *fmt, ...)
{
	va_list args;
	size_t n = strlen(logbuf);
	va_start(args, fmt);
	int len = vsnprintf(logbuf + n, sizeof(logbuf) - n, fmt, args);
	va_end(args);
	assert(len >= 0 && (size_t)len < sizeof(logbuf) - n);
}

static uint8_t *target;
static uint32_t stride, height, row_bytes, writes;
static void *copy(void *dst, const void *src, size_t n)
{
	if (target) {
		uintptr_t offset = (uintptr_t)dst - (uintptr_t)target;
		assert(offset < (size_t)stride * height && offset % stride == 0);
		assert(n == row_bytes);
		writes++;
	}
	return memcpy(dst, src, n);
}
#define memcpy copy
#include "kmstest.inc"
#undef memcpy

static void pictures(uint32_t w, uint32_t h)
{
	/* B, G, R, X. Keep channel selection independent of the renderer. */
	static const uint8_t pixels[8][4] = {
		{255,255,255,0}, {0,255,255,0}, {255,255,0,0}, {0,255,0,0},
		{255,0,255,0}, {0,0,255,0}, {255,0,0,0}, {32,32,32,0},
	};
	struct buf b[2] = {0};
	uint32_t *rows = malloc(2 * w * sizeof(*rows));
	row_bytes = w * 4;
	stride = row_bytes + 64;
	height = h;
	uint8_t *expected = malloc(2 * stride);
	assert(rows && expected);
	memset(expected, 0xa5, 2 * stride);
	for (uint32_t x = 0; x < w; x++) {
		unsigned int bar = x < 8 || x >= w - 8 ? 0 : x * 8 / w;
		memcpy(expected + x * 4, pixels[bar], 4);
		memcpy(expected + stride + x * 4, pixels[0], 4);
	}
	make_rows(rows, w);
	for (int j = 0; j < 2; j++) {
		b[j].pitch = stride;
		b[j].p = malloc((size_t)stride * h);
		assert(b[j].p);
		memset(b[j].p, 0xa5, (size_t)stride * h);
		background(&b[j], rows, w, h);
	}
	uint32_t updated = 0;
	for (uint32_t n = 0; n <= FLIPS; n++) {
		struct buf *back = &b[n & 1];
		uint32_t old = back->line, y0 = 60 + n * (h - 160) / FLIPS;
		target = back->p;
		writes = 0;
		move_line(back, rows, w, h, n);
		target = NULL;
		assert(back->line == y0);
		uint32_t dy = y0 - old;
		assert(writes == (old ? 2 * (dy < 24 ? dy : 24) : 24));
		if (n)
			updated += writes;
		for (uint32_t y = 0; y < h; y++) {
			int white = y < 8 || y >= h - 8 || (y >= y0 && y < y0 + 24);
			assert(!memcmp(back->p + (size_t)y * stride, expected + white * stride, stride));
		}
	}
	printf("PASS: %ux%u, %d flips, %u updated rows, intact padding\n", w, h, FLIPS, updated);
	free(b[0].p);
	free(b[1].p);
	free(expected);
	free(rows);
}

static void packets(void)
{
	struct drm_mode_crtc_page_flip f = { .crtc_id = 77, .user_data = 19 };
	struct drm_event_vblank v = { .base = {2, sizeof(v)}, .user_data = 19,
		.tv_sec = 78, .tv_usec = 45000, .sequence = 234, .crtc_id = 77 }, out;
	struct drm_event unrelated = { 1, sizeof(unrelated) };
	char data[2 * sizeof(v) + 1];
	char *p = data + 1; /* event boundaries need not have natural C alignment */
	memcpy(p, &unrelated, sizeof(unrelated));
	memcpy(p + sizeof(unrelated), &v, sizeof(v));
	assert(!completion(p, sizeof(unrelated), &f, &out));
	assert(completion(p, sizeof(unrelated) + sizeof(v), &f, &out) == 1);
	assert(out.sequence == 234 && out.tv_usec == 45000);
	memcpy(p, &v, sizeof(v));
	memcpy(p + sizeof(v), &v, sizeof(v));
	assert(completion(p, 2 * sizeof(v), &f, &out) < 0);
	assert(completion(p, sizeof(v) + 1, &f, &out) < 0);
	assert(completion(p, sizeof(v) - 1, &f, &out) < 0);
	f.user_data++;
	assert(completion(p, sizeof(v), &f, &out) < 0);
	f.user_data--;
	f.crtc_id++;
	assert(completion(p, sizeof(v), &f, &out) < 0);
	f.crtc_id--;
	v.tv_usec = 1000000;
	assert(completion((const char *)&v, sizeof(v), &f, &out) < 0);
	v.tv_usec = 0;
	v.base.length = 0;
	assert(completion((const char *)&v, sizeof(v), &f, &out) < 0);
	puts("PASS: event framing, duplicate, cookie, CRTC and timestamp checks");
}

static int trace(struct drm_event_vblank *v, uint32_t first, uint32_t end)
{
	logbuf[0] = 0;
	return cadence(v, first, end);
}

static void timing(void)
{
	/* Synthetic intervals. Totals alone cannot reconstruct a real trace. */
	struct drm_event_vblank v[FLIPS] = {0};
	uint32_t start = UINT32_MAX - 2, seq = start;
	uint64_t us = 990000;
	assert(!trace(v, 0, 0));
	for (int i = 0; i < FLIPS; i++) {
		unsigned int delta = i < 8 ? 1 : 2;
		seq += delta;
		us += delta * 8333;
		v[i].sequence = seq;
		v[i].tv_sec = us / 1000000;
		v[i].tv_usec = us % 1000000;
	}
	assert(seq - start == 472 && trace(v, start, seq));
	assert(strstr(logbuf, "delta 0=0 1=7 2=232 3=0 4+=0 back=0 outside=0 extra_vblanks=232"));
	assert(strstr(logbuf, "n=239 ") && strstr(logbuf, "min=8333 p50=16666 p95=16666 max=16666"));
	assert(!trace(v, start, seq - 1));
	v[FLIPS - 1].sequence += 2;
	v[FLIPS - 2].sequence--;
	assert(trace(v, start, seq + 2) && strstr(logbuf, "4+=1"));
	v[3].sequence = v[2].sequence;
	assert(!trace(v, start, seq + 2) && strstr(logbuf, "delta 0=1"));
	v[3].sequence--;
	assert(!trace(v, start, seq + 2) && strstr(logbuf, "back=1"));
	v[3].sequence += 2;
	v[4].tv_sec = v[3].tv_sec;
	v[4].tv_usec = v[3].tv_usec;
	assert(!trace(v, start, seq + 2) && strstr(logbuf, "bad_time=1"));
	puts("PASS: 32-bit wrap, vblank gaps, percentiles, non-advancing and out-of-range events");
}

int main(void)
{
	pictures(1200, 2670);
	pictures(257, 241);
	packets();
	timing();
	return 0;
}
