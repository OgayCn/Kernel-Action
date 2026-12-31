// SPDX-License-Identifier: GPL-2.0-only
/* Synthetic packet generator. No device, input stream or output file. */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

enum { O_RDONLY = 0, O_CLOEXEC = 1, O_NONBLOCK = 2, POLLIN = 1, POLLERR = 8, POLLHUP = 16, POLLNVAL = 32 };
struct pollfd { int fd, events, revents; };
static int fake_open(const char *, int);
static int fake_read(int, void *, size_t);
static int fake_close(int);
static int fake_poll(struct pollfd *, int, int);
static int fake_print(int, const char *, ...);
static int64_t clock_ns(void);
#define main run_test
#define open fake_open
#define read fake_read
#define close fake_close
#define poll fake_poll
#define dprintf fake_print
#define ssize_t int
#include "timed.inc"
#undef main

static unsigned int nsamples, prompts, opened, closed;
static int64_t ms = 40000;
static unsigned int backlog;
static const char *scenario;
static int is(const char *s) { return !strcmp(s, scenario); }
static int64_t clock_ns(void) { return ms * NS_MS; }

static void set16(unsigned char *p, uint16_t v)
{
	p[0] = v;
	p[1] = v >> 8;
}

static void set32(unsigned char *p, uint32_t v)
{
	set16(p, v);
	set16(p + 2, v >> 16);
}

static int fake_print(int fd, const char *fmt, ...)
{
	if (fd == 3) {
		const char *cue[] = { "REST ", "ONE ", "LIFT ", "TWO ", "LIFT " };
		assert(prompts < 5 && strstr(fmt, cue[prompts]));
		if (!prompts) {
			va_list title;
			va_start(title, fmt);
			assert(strstr(va_arg(title, const char *), is("noise") ? "WATCH ONLY" : "FOLLOW NOW"));
			va_end(title);
		}
		prompts++;
		return 1;
	}
	assert(fd == 4 && (!strncmp(fmt, "LEVEL: ", 7) || !strncmp(fmt, "PAIR: ", 6)));
	va_list ap;
	va_start(ap, fmt);
	int rc = vprintf(fmt, ap);
	va_end(ap);
	return rc;
}

static int fake_open(const char *path, int flags)
{
	if (!strcmp(path, "/dev/houji-touch-raw")) {
		assert(flags == (O_RDONLY | O_CLOEXEC | O_NONBLOCK));
		assert(++opened == 1 && prompts == 1);
		return is("absent") ? -1 : 10;
	}
	assert(flags == (O_RDONLY | O_CLOEXEC));
	if (!strcmp(path, TCM_DEBUG "recoveries"))
		return 11;
	assert(!strcmp(path, TCM_DEBUG "counters"));
	return 12;
}

static int fake_close(int fd)
{
	if (fd == 10)
		closed++;
	return 0;
}

static int fake_poll(struct pollfd *p, int count, int timeout)
{
	assert(p->fd == 10 && count == 1 && timeout > 0 && timeout <= 6000);
	if (is("disconnected")) {
		p->revents = POLLHUP;
		return 1;
	}
	if (timeout < 8 || is("silent")) {
		ms += timeout;
		return 0;
	}
	/* Stop the consumer so packets from just before H1 and H2 become
	 * readable together exactly at their opening boundary. */
	if (is("queued") && (ms == 45800 || ms == 47800 || ms == 53800 || ms == 55800)) {
		ms += 200;
		backlog = 24;
	} else if (is("small-queue") &&
		   (ms == 45952 || ms == 47952 || ms == 53952 || ms == 55952)) {
		ms += 48;
		backlog = 5;
	} else if (backlog) {
		backlog--;
	} else {
		ms += 8;
	}
	p->revents = POLLIN;
	return 1;
}

static int fake_read(int fd, void *buf, size_t cap)
{
	unsigned char *b = buf;
	if (fd == 11)
		return snprintf(buf, cap, "0\n");
	if (fd == 12)
		return snprintf(buf, cap, "irq=%u c0=%u c0_1564=%u native_11=0 other=0 message_errors=0 "
				"parse_errors=0 empty=0 inactive=0 active=0 multi=0 pressed=0 released=0 forced=0\n",
				nsamples, nsamples, nsamples);
	assert(fd == 10 && cap == RECORD && !closed);
	if (is("overflow")) {
		errno = EOVERFLOW;
		return -1;
	}
	nsamples++;
	uint64_t now = clock_ns() - backlog * 8LL * NS_MS;
	if (is("future"))
		now++;
	if (is("old"))
		now -= 50 * NS_MS + 1;
	if (is("boundary"))
		now -= 9 * NS_MS;
	uint32_t seq = UINT32_MAX - 1500 + nsamples;
	if (is("skip") && nsamples == 300)
		seq++;
	if (is("late") && nsamples == 300)
		now += 50000000;
	memset(b, 0, RECORD);
	memcpy(b, "HTRF", 4);
	set32(b + 4, seq);
	set32(b + 8, now);
	set32(b + 12, now >> 32);
	set16(b + 16, PAYLOAD);
	unsigned char *p = b + HTRF;
	set16(p, 0x5aa5);
	set32(p + 8, 386);
	set32(p + 16, ~386u);
	set16(p + 44, PAYLOAD);
	set16(p + 46, PAYLOAD);
	p[48] = is("dimensions") ? 39 : COLS;
	p[49] = ROWS;
	int active = (ms >= 45000 && ms < 49000) || (ms >= 53000 && ms < 57000);
	if (is("queued") || is("aligned") || is("small-queue")) {
		unsigned dt = now / NS_MS - 40000;
		unsigned width = is("queued") ? 192 : 40;
		active = (dt >= 6000 - width && dt < 6000) || (dt >= 8000 - width && dt < 8000) ||
			 (dt >= 14000 - width && dt < 14000) || (dt >= 16000 - width && dt < 16000);
	}
	if (is("boundary"))
		active = ms == 44008 || ms == 52008;
	if (is("stuck") && ms > 45100)
		active = 1;
	if (is("idle") && ms > 42200 && ms < 43800)
		active = 1;
	for (int i = 0; i < CELLS; ++i) {
		int value = (int)((i + nsamples) % 5) - 2;
		if (active && !is("noise")) {
			if (is("global"))
				value += 80;
			else if (is("wide"))
				value += i & 1 ? 100 : -100;
			else if (i < (is("single-spike") ? 1 : 6))
				value += is("negative") ? -71 :
					(is("aligned") || is("small-queue")) ? 500 : is("queued") ? 144 : 71;
		}
		set16(p + 64 + 2 * i, value);
	}
	uint32_t add = 0, parity = 0xa55a;
	for (int off = 20; off < PAYLOAD; off += 4) {
		uint32_t v = word32(p + off);
		add += v;
		parity ^= v;
	}
	uint32_t reported = add + parity + (is("damaged") && nsamples == 620);
	set32(p + 4, reported);
	set32(p + 12, ~reported);
	return is("truncated") ? RECORD - 1 : RECORD;
}

int main(int argc, char **argv)
{
	assert(argc == 2);
	scenario = argv[1];
	char *args[] = { "sensor", is("noise") ? "--watch" : "--press", NULL };
	char *invalid[] = { "sensor", "--unknown", NULL };
	assert(run_test(1, args) == 2 && run_test(2, invalid) == 2 && !prompts && !opened);
	int rc = run_test(2, args);
	if (is("absent") || is("disconnected") || is("overflow")) {
		assert(rc && prompts == 1 && closed == !is("absent"));
		return 0;
	}
	assert(!rc && opened == 1 && closed == 1 && prompts == 5 && ms == 60000);
	return 0;
}
