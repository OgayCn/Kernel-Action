// SPDX-License-Identifier: GPL-2.0-only
/*
 * Bring-up aid: copy one raw Android screenshot (screencap output on stdin)
 * to a Linux framebuffer, scaled to the panel width. Lets us see the system
 * on the real panel before its display service can drive it.
 *
 * mirror <fb> [width height stride]   explicit geometry is for testing
 */
#include <fcntl.h>
#include <linux/fb.h>
#include <linux/kd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static int read_all(int fd, void *buf, size_t len)
{
	uint8_t *p = buf;

	while (len) {
		ssize_t n = read(fd, p, len);

		if (n <= 0)
			return -1;
		p += n;
		len -= n;
	}
	return 0;
}

int main(int argc, char **argv)
{
	struct fb_var_screeninfo var = { .bits_per_pixel = 32, .red = { .offset = 16 }, .green = { .offset = 8 } };
	struct fb_fix_screeninfo fix = { 0 };
	uint32_t hdr[4], w, h, dw, dh, top, x, y;
	uint8_t *src, *dst;
	size_t size, done = 0, i, lit = 0;
	uint64_t hash = 0xcbf29ce484222325ULL;
	int fd, tty;

	/* Called as "textmode": hand the panel back to the text console. */
	if (strstr(argv[0], "textmode")) {
		tty = open("/dev/tty1", O_RDWR);
		return tty < 0 || ioctl(tty, KDSETMODE, KD_TEXT) ? 1 : 0;
	}
	if (argc != 2 && argc != 5)
		return 2;
	/* width, height, format, dataspace; format 1 is RGBA_8888, 2 is RGBX. */
	if (read_all(0, hdr, sizeof(hdr)) || (hdr[2] != 1 && hdr[2] != 2) ||
	    !hdr[0] || !hdr[1] || hdr[0] > 8192 || hdr[1] > 8192) {
		fprintf(stderr, "mirror: no usable screenshot\n");
		return 1;
	}
	w = hdr[0];
	h = hdr[1];
	src = malloc((size_t)w * h * 4);
	if (!src || read_all(0, src, (size_t)w * h * 4)) {
		fprintf(stderr, "mirror: short screenshot\n");
		return 1;
	}

	/* The fourth byte of a pixel may hold anything: judge the colours only. */
	for (i = 0; i < (size_t)w * h; i++) {
		const uint8_t *p = src + i * 4;

		lit += p[0] > 16 || p[1] > 16 || p[2] > 16;
		hash = (hash ^ (p[0] | p[1] << 8 | p[2] << 16)) * 0x100000001b3ULL;
	}

	fd = open(argv[1], O_RDWR);
	if (fd < 0) {
		perror("mirror: framebuffer");
		return 1;
	}
	if (argc == 5) {
		var.xres = atoi(argv[2]);
		var.yres = atoi(argv[3]);
		fix.line_length = atoi(argv[4]);
	} else {
		if (ioctl(fd, FBIOGET_VSCREENINFO, &var) || ioctl(fd, FBIOGET_FSCREENINFO, &fix)) {
			perror("mirror: geometry");
			return 1;
		}
		/* Stop the text console from drawing over the picture. */
		tty = open("/dev/tty1", O_RDWR);
		if (tty >= 0)
			ioctl(tty, KDSETMODE, KD_GRAPHICS);
	}
	if (var.bits_per_pixel != 32 || fix.line_length < var.xres * 4) {
		fprintf(stderr, "mirror: unsupported format, %u bpp\n", var.bits_per_pixel);
		return 1;
	}

	dw = var.xres;
	dh = (uint64_t)h * dw / w;
	if (dh > var.yres) {
		dh = var.yres;
		dw = (uint64_t)w * dh / h;
	}
	top = (var.yres - dh) / 2;
	fprintf(stderr, "mirror: picture %ux%u, screen %ux%u stride %u, drawn %ux%u at %u,%u\n",
		w, h, var.xres, var.yres, fix.line_length, dw, dh, (var.xres - dw) / 2, top);
	size = (size_t)fix.line_length * var.yres;
	dst = calloc(1, size);
	if (!dst)
		return 1;
	for (y = 0; y < dh; y++) {
		const uint8_t *s = src + (size_t)(y * h / dh) * w * 4;
		uint32_t *d = (uint32_t *)(dst + (size_t)(top + y) * fix.line_length) + (var.xres - dw) / 2;

		for (x = 0; x < dw; x++) {
			const uint8_t *p = s + (size_t)(x * w / dw) * 4;

			d[x] = (uint32_t)p[0] << var.red.offset | (uint32_t)p[1] << var.green.offset |
			       (uint32_t)p[2] << var.blue.offset;
		}
	}
	while (done < size) {
		ssize_t n = pwrite(fd, dst + done, size - done, done);

		if (n <= 0) {
			perror("mirror: write");
			return 1;
		}
		done += n;
	}
	/* Last line, read by the agent: only printed for a frame that was shown. */
	fprintf(stderr, "PICTURE %zu %016llx\n", lit, (unsigned long long)hash);
	return 0;
}
