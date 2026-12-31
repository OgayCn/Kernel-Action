// SPDX-License-Identifier: GPL-2.0-only
/*
 * One foreground test before the display transition. FD 3 is the text
 * console, stdout carries only four debugfs counter snapshots for touch.sh,
 * and FD 4 carries six aggregate lines. Never record controller packets.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include "touch-level.h"

#define NS_MS 1000000LL
#define TCM_DEBUG "/sys/kernel/debug/houji-touch/"

static int64_t clock_ns(void)
{
	struct timespec t;
	if (clock_gettime(CLOCK_MONOTONIC, &t))
		return -1;
	return (int64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static int read_counts(const char *path, char *dest, int size)
{
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return -1;
	ssize_t n = read(fd, dest, size);
	int rc = close(fd);
	if (rc || n <= 1 || n >= size || dest[n - 1] != '\n')
		return -1;
	dest[n - 1] = 0;
	return 0;
}

static int snapshot(void)
{
	char recoveries[32], counts[640];
	int64_t before = clock_ns();
	if (before < 0 ||
	    read_counts(TCM_DEBUG "recoveries", recoveries, sizeof(recoveries)) ||
	    read_counts(TCM_DEBUG "counters", counts, sizeof(counts)))
		return -1;
	int64_t after = clock_ns();
	if (after < before || after - before > 200 * NS_MS)
		return -1;
	return printf("%.2f %.2f %s %s\n", before / 1e9, after / 1e9, recoveries, counts) < 0 ? -1 : 0;
}

/* Bounded even when no IRQ arrives. Keep the two 0.5 s release transitions
 * out of the reference windows, but still check their packet integrity. */
static int sample(int fd, struct sensor *s, int phase, int duration)
{
	unsigned char packet[RECORD];
	struct pollfd p = { .fd = fd, .events = POLLIN };
	int64_t start = clock_ns();
	if (start < 0)
		return -1;
	for (;;) {
		int64_t t = clock_ns();
		if (t < start || t - start > (duration + 200) * NS_MS)
			return -1;
		int64_t left = duration * NS_MS - (t - start);
		if (left <= 0)
			return 0;
		int rc = poll(&p, 1, (int)((left + NS_MS - 1) / NS_MS));
		if (!rc || (rc < 0 && errno == EINTR))
			continue;
		if (rc < 0 || !(p.revents & POLLIN) || (p.revents & (POLLERR | POLLHUP | POLLNVAL)))
			return -1;
		ssize_t n = read(fd, packet, sizeof(packet));
		if (n < 0 && (errno == EINTR || errno == EAGAIN))
			continue;
		if (n <= 0 || s->received >= 5000)
			return -1;
		observe(s, packet, n, phase);
	}
}

static int summary(const struct sensor *s)
{
	static const char *const names[] = { "idle", "single", "rest1", "double", "rest2" };
	if (dprintf(4, "LEVEL: v1 read=%u valid=%u shape=%u checksum=%u gaps=%u timing=%u train=%u\n",
		    s->received, s->verified, s->shape, s->checksum, s->lost, s->timing, s->train) < 0)
		return -1;
	for (int i = 0; i < PERIODS; i++) {
		const struct level *w = s->windows + i;
		if (dprintf(4, "LEVEL: %s frames=%u pos=%u neg=%u broad=%u common=%u peak=%u\n",
			    names[i], w->frames, w->positive, w->negative, w->broad, w->common, w->peak) < 0)
			return -1;
	}
	return 0;
}

int main(void)
{
	struct sensor s = { 0 };
	int fd, rc;
	if (dprintf(3, "\033[2J\033[H\n\n TOUCH 1/3   Hands off for 4 seconds.\n"
		       " Sensor test only. No touches or coordinates are saved.\n") < 0)
		return 1;
	fd = open("/dev/houji-touch-raw", O_RDONLY | O_NONBLOCK | O_CLOEXEC);
	if (fd < 0)
		return 1;
	rc = snapshot() || sample(fd, &s, -1, 2000) || sample(fd, &s, 0, 2000) || snapshot() ||
	     dprintf(3, "\n TOUCH 2/3   One finger at center. Hold until Hands off.\n") < 0 ||
	     sample(fd, &s, 1, 6000) || dprintf(3, " Hands off. Lift now.\n") < 0 ||
	     sample(fd, &s, PERIODS, 500) || sample(fd, &s, 2, 1500) || snapshot() ||
	     dprintf(3, "\n TOUCH 3/3   Two fingers apart. Hold until Hands off.\n") < 0 ||
	     sample(fd, &s, 3, 6000) || dprintf(3, " Hands off. Lift both now.\n") < 0 ||
	     sample(fd, &s, PERIODS, 500) || sample(fd, &s, 4, 1500) || snapshot();
	if (close(fd) || rc || fflush(stdout))
		return 1;
	return summary(&s) ? 1 : 0;
}
