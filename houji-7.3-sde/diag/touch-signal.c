// SPDX-License-Identifier: GPL-2.0-only
/*
 * One of two foreground trials before the display transition. FD 3 is the text
 * console, stdout carries only four debugfs counter snapshots for touch.sh,
 * and FD 4 carries only aggregate summaries. Never record controller packets.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include "touch-level.h"
#include "touch-pair.h"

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
static int sample(int fd, struct sensor *s, struct touch_pair *pair, int phase, int duration)
{
	unsigned char packet[RECORD];
	struct pollfd p = { .fd = fd, .events = POLLIN };
	int64_t start = clock_ns();
	if (start < 0 || phase < -1 || phase > PERIODS)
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
		unsigned int before = s->verified;
		int64_t at = clock_ns();
		if (at < start)
			return -1;
		observe(s, packet, n, (uint64_t)at);
		if (before == s->verified || s->timing || phase == PERIODS)
			continue;
		/* houji_tcm records ktime_get_ns() at enqueue. Compare that
		 * CLOCK_MONOTONIC timestamp to the cue even if userspace had
		 * to wait for the scheduler. Check packets in gaps and on the
		 * closing boundary for continuity, but do not reassign them. */
		uint64_t stamp = s->previous_ns;
		if (stamp < (uint64_t)start || stamp - start >= (uint64_t)duration * NS_MS)
			continue;
		int64_t ms = (stamp - start) / NS_MS;
		const unsigned char *data = packet + HTRF + 64;
		measure(s, data, phase);
		/* P and R use the last second before the next cue. H1 and H2
		 * share no frames. A lift cannot be inferred by subtracting the
		 * very same noisy H estimate in two opposite directions. */
		if (phase == 0 && ms >= 1000 && ms < 2000)
			touch_pair_add(pair, TP_PRE, data);
		if (phase == 1 || phase == 3) {
			if (ms >= 2000 && ms < 3000)
				touch_pair_add(pair, TP_H1, data);
			if (ms >= 4000 && ms < 5000)
				touch_pair_add(pair, TP_H2, data);
		}
		if ((phase == 2 || phase == 4) && ms >= 500 && ms < 1500)
			touch_pair_add(pair, TP_R, data);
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

static int paired_summary(const struct pair_result *r, const char *name)
{
	return dprintf(4, "PAIR: %s pre=%u on=%u off=%u tail=%u pair=%u common=%u\n",
		       name, r->pre, r->on, r->off, r->tail, r->pair, r->common) < 0;
}

int main(int argc, char **argv)
{
	struct sensor s = { 0 };
	struct touch_pair pair = { 0 };
	struct pair_result single, both;
	int fd, rc;
	if (argc != 2 || (strcmp(argv[1], "--watch") && strcmp(argv[1], "--press")))
		return 2;
	const char *title = !strcmp(argv[1], "--watch")
		? "ROUND 1/2    WATCH ONLY. Do not touch, even for ONE and TWO."
		: "ROUND 2/2    FOLLOW NOW. Hold each touch until the LIFT line.";

	/* Change the title before training. All subsequent text changes
	 * are identical in the no-contact control and the active trial. */
	if (dprintf(3, "\033[2J\033[H\n\n %s\n\n"
		       " No touches or coordinates are saved.\n\n"
		       " REST    Hands off for 4 seconds.\n", title) < 0)
		return 1;
	fd = open("/dev/houji-touch-raw", O_RDONLY | O_NONBLOCK | O_CLOEXEC);
	if (fd < 0)
		return 1;
	rc = snapshot() || sample(fd, &s, &pair, -1, 2000) || sample(fd, &s, &pair, 0, 2000) || snapshot() ||
	     dprintf(3, "\n ONE     One finger at center.\n") < 0 ||
	     sample(fd, &s, &pair, 1, 6000) || dprintf(3, " LIFT    Hands off now.\n") < 0 ||
	     sample(fd, &s, &pair, PERIODS, 500) || sample(fd, &s, &pair, 2, 1500) || snapshot();
	if (rc) {
		close(fd);
		return 1;
	}
	int first = touch_pair_finish(&pair, s.mean, s.m2, s.train, &single);
	rc = dprintf(3, "\n TWO     Two fingers apart.\n") < 0 ||
	     sample(fd, &s, &pair, 3, 6000) || dprintf(3, " LIFT    Hands off now.\n") < 0 ||
	     sample(fd, &s, &pair, PERIODS, 500) || sample(fd, &s, &pair, 4, 1500) || snapshot();
	if (close(fd) || rc || fflush(stdout))
		return 1;
	if (first || touch_pair_finish(&pair, s.mean, s.m2, s.train, &both) ||
	    s.shape || s.checksum || s.lost || s.timing) {
		if (dprintf(4, "PAIR: unavailable\n") < 0)
			return 1;
	} else if (paired_summary(&single, "single") || paired_summary(&both, "double")) {
		return 1;
	}
	return summary(&s) ? 1 : 0;
}
