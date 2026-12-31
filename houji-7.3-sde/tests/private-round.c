// SPDX-License-Identifier: GPL-2.0-only
/* No DRM, signals or wall clock. Deliberately provide no standard flip,
 * event, vblank, modeset or ioctl helpers to the included implementation.
 */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

enum { FLIPS = 240, SIGUSR1 = 1, SIGUSR2 = 2 };
struct buf { uint32_t fb; };
struct drm_mode_crtc { uint32_t crtc_id; struct { unsigned hdisplay, vdisplay; } mode; };
struct private_path { unsigned commits, pairs; };
static struct { unsigned crtc, commits, sync_ok; } screen;
static struct buf buffers[2];
static const uint32_t rows[] = { 1 };
static const unsigned command = SIGUSR1 | SIGUSR2;

enum scenario {
	OK, SHORT_COMMIT, EXTRA_COMMIT, SHORT_SYNC, EXTRA_SYNC, SAME_FB, PREPARE,
	STALE, STOP, SECOND, CONFLICT, INTERRUPT, EXPIRED, LATE, WAIT_TIMEOUT,
	SYNC_START, SYNC_END, COMMIT, PAIR_TIMEOUT, BAD_STAMP, LOST_COMMIT,
	LOST_PAIR, SLOW, SLOW_LAST, FROZEN
};
static struct mock {
	enum scenario mode;
	unsigned prepared, ready, waits, begun, step, updates, stopped, verified;
	double clock;
} m;

static double now(void) { return m.clock; }

static int private_prepare(struct private_path *p, int fd, uint32_t connector)
{
	assert(!m.prepared++ && fd == 7 && connector == 12);
	*p = (struct private_path){0};
	return m.mode == PREPARE;
}

static int pending_set(unsigned *set)
{
	*set = !m.waits ? (m.mode == STALE ? SIGUSR1 : 0) :
	       m.mode == SECOND ? SIGUSR1 : m.mode == CONFLICT ? SIGUSR2 : 0;
	return 0;
}

static int wait_signal(const unsigned *set, void *info, const struct timespec *t)
{
	assert(m.ready && !m.begun && set == &command && !info && m.waits < 2);
	assert(t->tv_sec == 30 - m.clock && !t->tv_nsec);
	if (++m.waits == 1 && (m.mode == INTERRUPT || m.mode == EXPIRED)) {
		m.clock = m.mode == INTERRUPT ? 1 : 30;
		errno = EINTR;
		return -1;
	}
	if (m.mode == WAIT_TIMEOUT) {
		errno = EAGAIN;
		return -1;
	}
	if (m.mode == LATE)
		m.clock = 30;
	return m.mode == STOP ? SIGUSR2 : SIGUSR1;
}

static void say(const char *fmt, ...)
{
	char msg[128];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(msg, sizeof(msg), fmt, ap);
	va_end(ap);
	if (!strcmp(msg, "PRIVATE READY"))
		assert(m.prepared && !m.ready++);
	else if (!strcmp(msg, "PRIVATE BEGIN release retire"))
		assert(m.ready && m.waits && !m.begun++);
	else if (!strcmp(msg, "PRIVATE verified commits=240 pairs=240 elapsed_us=1875000"))
		assert(m.updates == 240 && !m.verified++);
	else if (!strcmp(msg, "PRIVATE property discovery FAILED"))
		assert(m.mode == PREPARE);
	else {
		unsigned n, commits, pairs, rc;
		assert(sscanf(msg, "PRIVATE stopped at %u commits=%u pairs=%u rc=%u",
			      &n, &commits, &pairs, &rc) == 4);
		assert(n == 17 && commits == (m.mode == COMMIT ? 16 : 17) && pairs == 16);
		assert(rc == (m.mode == COMMIT ? 1 : m.mode == BAD_STAMP ? 3 : 124));
		assert(!m.stopped++);
	}
}

static int sync_write(struct buf *b, int end)
{
	assert(m.begun && b == &buffers[(m.updates + 1) & 1]);
	assert(m.step++ == (end ? 2 : 0));
	return m.updates == 16 && m.mode == (end ? SYNC_END : SYNC_START);
}

static void move_line(struct buf *b, const uint32_t *r, unsigned w, unsigned h, unsigned n)
{
	assert(m.step++ == 1 && n == m.updates + 1 && b == &buffers[n & 1]);
	assert(r == rows && w == 1200 && h == 2670);
}

static int private_update(struct private_path *p, int fd, uint32_t fb)
{
	unsigned n = ++m.updates;
	assert(fd == 7 && n <= 240 && m.step == 3 && fb == (n & 1 ? 99 : 42));
	assert(p->commits == n - 1 && p->pairs == n - 1);
	m.step = 0;
	if (m.mode != FROZEN)
		m.clock += 1. / 128;
	if ((n == 17 && m.mode == SLOW) || (n == 240 && m.mode == SLOW_LAST))
		m.clock += 8;
	if (n == 17 && m.mode == COMMIT)
		return 1;
	p->commits += n != 17 || m.mode != LOST_COMMIT;
	if (n == 17 && (m.mode == PAIR_TIMEOUT || m.mode == BAD_STAMP))
		return m.mode == BAD_STAMP ? 3 : 124;
	p->pairs += n != 17 || m.mode != LOST_PAIR;
	return 0;
}

#define sigset_t unsigned
#define sigpending pending_set
#define sigismember(s, x) (*(s) & (x))
#define sigtimedwait wait_signal
#include "kms-private-round.h"

static void check(enum scenario mode, int result, unsigned updates)
{
	const struct drm_mode_crtc set = { 13, { 1200, 2670 } };
	unsigned commits = 480 + (mode == EXTRA_COMMIT) - (mode == SHORT_COMMIT);
	unsigned sync = 480 + (mode == EXTRA_SYNC) - (mode == SHORT_SYNC);
	m = (struct mock){ .mode = mode };
	screen.crtc = 13;
	screen.commits = commits;
	screen.sync_ok = sync;
	buffers[0].fb = 42;
	buffers[1].fb = mode == SAME_FB ? 42 : 99;
	assert(private_round(&command, 7, 12, &set, buffers, rows) == result);
	assert(screen.commits == commits && screen.sync_ok == sync && screen.crtc == 13);
	assert(m.prepared == !(mode >= SHORT_COMMIT && mode <= SAME_FB));
	assert(m.ready == (m.prepared && mode != PREPARE && mode != STALE));
	assert(m.waits == m.ready + (mode == INTERRUPT));
	assert(m.begun == !!updates && m.updates == updates && m.verified == !result);
	assert(m.stopped == (mode == COMMIT || mode == PAIR_TIMEOUT || mode == BAD_STAMP));
	assert(m.step == (mode == SYNC_START ? 1 : mode == SYNC_END ? 3 : 0));
}

int main(void)
{
	check(OK, 0, 240);
	for (int mode = SHORT_COMMIT; mode <= CONFLICT; ++mode)
		check(mode, 1, 0);
	check(INTERRUPT, 0, 240);
	check(EXPIRED, 124, 0);
	check(LATE, 124, 0);
	check(WAIT_TIMEOUT, 124, 0);
	check(SYNC_START, 1, 16);
	check(SYNC_END, 1, 16);
	check(COMMIT, 1, 17);
	check(PAIR_TIMEOUT, 124, 17);
	check(BAD_STAMP, 3, 17);
	check(LOST_COMMIT, 1, 17);
	check(LOST_PAIR, 1, 17);
	check(SLOW, 124, 17);
	check(SLOW_LAST, 124, 240);
	check(FROZEN, 124, 240);
	puts("PASS: 480 standard completions, private authorization, 240 alternating pairs and failures");
	return 0;
}
