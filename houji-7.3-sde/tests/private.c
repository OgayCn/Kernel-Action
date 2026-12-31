// SPDX-License-Identifier: GPL-2.0-only
/* Synthetic KMS ioctl replay. No real DRM, poll, clock or close operations. */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <linux/sync_file.h>
#if __has_include(<libdrm/drm.h>)
#include <libdrm/drm.h>
#include <libdrm/drm_fourcc.h>
#else
#include <drm/drm.h>
#include <drm/drm_fourcc.h>
#endif

enum { CARD = 9, PANEL = 52, CRTC = 37, PLANE = 81, FB = 103, N = 240 };
enum scenario {
	BOTH, RELEASE_FIRST, RETIRE_FIRST, INTERRUPTED, ZERO_FD, EQUAL_TS,
	NO_PLANE, NO_FB, NO_CRTC, NO_CONNECTOR, NO_CARD, NO_OFFSET_PROP, NO_RELEASE_PROP,
	NO_RETIRE_PROP, DUP_PROP, BAD_GET, BAD_TARGET,
	REJECT, REJECT_ONE, REJECT_TWO, MISSING_BOTH, MISSING_RELEASE, MISSING_RETIRE,
	FD_TOO_BIG, SAME_FD, CARD_FD, LATE_SUBMIT, FAILED_POLL, HUP, INVALID_FD,
	TO_RELEASE, TO_RETIRE, TO_BOTH, TO_LAST, LATE_POLL, EINTR_EXPIRED,
	FETCH_FAIL, EXTRA_CHILD, STUCK, FILE_ERROR, CHILD_ERROR, ZERO_TS, STALE_RELEASE,
	STALE_RETIRE, LATE_INFO, BAD_CLOSE_FIRST, BAD_CLOSE_LAST, CASES
};
static enum scenario scenario;
static struct {
	unsigned int objects, requested, accepted;
	unsigned int poll_calls, step, opened, closed, queries[2];
	int live[2], ready[2];
	double t;
} s;

static void say(const char *fmt, ...) { (void)fmt; }
static double now(void) { return s.t; }
static int synth_ioctl(int, unsigned long, void *);
static int synth_poll(struct pollfd *, nfds_t, int);
static int synth_close(int);
#define ioctl synth_ioctl
#define poll synth_poll
#define close synth_close
#include "../diag/kms-atomic.h"
#include "../diag/kms-private.h"
#undef ioctl
#undef poll
#undef close

/* The standard run has already finished. Deliberately expose an unused
 * standard output property and stale offset=1, with IDs in shuffled order.
 */
enum { RELEASE = 113, OFFSET = 114, RETIRE = 115, STANDARD = 116, FB_ID = 102 };
static int props(struct drm_mode_obj_get_properties *p)
{
	uint32_t *k = (void *)(uintptr_t)p->props_ptr;
	uint64_t *v = (void *)(uintptr_t)p->prop_values_ptr;
	assert(p->count_props >= 4 && ++s.objects <= 2 && !s.requested);
	if (p->obj_type == DRM_MODE_OBJECT_CRTC) {
		assert(p->obj_id == CRTC);
		k[0] = STANDARD;
		v[0] = 0;
		p->count_props = 1;
		if (scenario != NO_RELEASE_PROP) {
			v[p->count_props] = UINT64_MAX;
			k[p->count_props++] = RELEASE;
		}
		if (scenario != NO_OFFSET_PROP) {
			v[p->count_props] = 1;
			k[p->count_props++] = OFFSET;
		}
		if (scenario == DUP_PROP) {
			v[p->count_props] = UINT64_MAX;
			k[p->count_props++] = RELEASE;
		}
	} else {
		assert(p->obj_type == DRM_MODE_OBJECT_CONNECTOR && p->obj_id == PANEL);
		k[0] = RETIRE;
		v[0] = UINT64_MAX;
		p->count_props = 1;
	}
	return 0;
}

static int fd_for(int i) { return i ? 21 : scenario == ZERO_FD ? 0 : 13; }

static void install(uint64_t *slot, int i)
{
	assert(!s.live[i] && *slot == UINT64_MAX);
	*slot = fd_for(i);
	s.live[i] = 1;
	s.opened++;
}

static int commit(struct drm_mode_atomic *a)
{
	uint32_t *obj = (void *)(uintptr_t)a->objs_ptr;
	uint32_t *cnt = (void *)(uintptr_t)a->count_props_ptr;
	uint32_t *key = (void *)(uintptr_t)a->props_ptr;
	uint64_t *v = (void *)(uintptr_t)a->prop_values_ptr;
	assert(a->count_objs == 3 && !a->user_data && !a->reserved);
	assert(!(a->flags & DRM_MODE_PAGE_FLIP_EVENT));
	assert(s.objects == 2 && a->flags == DRM_MODE_ATOMIC_NONBLOCK);
	assert(obj[0] == PLANE && obj[1] == CRTC && obj[2] == PANEL);
	assert(cnt[0] == 1 && cnt[1] == 2 && cnt[2] == 1);
	assert(key[0] == FB_ID && key[1] == OFFSET && key[2] == RELEASE && key[3] == RETIRE);
	assert(v[0] == FB + ((s.requested + 1) & 1) && v[1] == 0);
	assert(v[2] && v[3] && v[2] != v[3] && !(v[2] % 8) && !(v[3] % 8));

	uint64_t *rel = (void *)(uintptr_t)v[2], *ret = (void *)(uintptr_t)v[3];
	assert(*rel == UINT64_MAX && *ret == UINT64_MAX);
	assert(!s.live[0] && !s.live[1] && s.opened == s.closed);
	assert(s.queries[0] == s.requested && s.queries[1] == s.requested);
	s.ready[0] = s.ready[1] = s.step = 0;
	s.requested++;
	if (scenario == REJECT)
		return -1;
	if (scenario != MISSING_BOTH && scenario != MISSING_RELEASE)
		install(rel, 0);
	if (scenario == REJECT_ONE) {
		errno = EINTR;
		return -1;
	}
	if (scenario == SAME_FD)
		*ret = *rel;
	else if (scenario == CARD_FD)
		*ret = CARD;
	else if (scenario == FD_TOO_BIG)
		*ret = ((uint64_t)1 << 32) + 21;
	else if (scenario != MISSING_BOTH && scenario != MISSING_RETIRE)
		install(ret, 1);
	if (scenario == REJECT_TWO) {
		errno = EAGAIN;
		return -1;
	}
	if (scenario == LATE_SUBMIT)
		s.t += 2.5;
	s.accepted++;
	return 0;
}

static int query(int fd, struct sync_file_info *info)
{
	int i = fd == fd_for(1);
	struct sync_fence_info *f = (void *)(uintptr_t)info->sync_fence_info;
	assert(fd == fd_for(i) && s.live[i] && s.ready[i]);
	assert(++s.queries[i] == s.requested && info->num_fences == 1 && f);
	info->num_fences = scenario == EXTRA_CHILD ? 2 : 1;
	info->status = scenario == FILE_ERROR ? -EIO : scenario == STUCK ? 0 : 1;
	f->status = scenario == CHILD_ERROR ? -EIO : 1;
	f->timestamp_ns = 1000000000ULL + 10000000ULL * s.requested;
	if (scenario != EQUAL_TS && (i == (scenario == RELEASE_FIRST)))
		f->timestamp_ns += 50000;
	if (scenario == ZERO_TS)
		f->timestamp_ns = 0;
	if (s.requested == 2 && scenario == (i ? STALE_RETIRE : STALE_RELEASE))
		f->timestamp_ns -= 10000000;
	if (scenario == LATE_INFO && i)
		s.t += 3;
	return scenario == FETCH_FAIL ? -1 : 0;
}

static int synth_ioctl(int fd, unsigned long req, void *arg)
{
	if (req == SYNC_IOC_FILE_INFO)
		return query(fd, arg);
	assert(fd == CARD);
	switch (req) {
	case DRM_IOCTL_MODE_OBJ_GETPROPERTIES:
		return props(arg);
	case DRM_IOCTL_MODE_GETPROPERTY: {
		struct drm_mode_get_property *q = arg;
		if (scenario == BAD_GET)
			return -1;
		switch (q->prop_id) {
		case STANDARD:
			strcpy(q->name, "OUT_FENCE_PTR");
			break;
		case OFFSET:
			strcpy(q->name, "output_fence_offset");
			break;
		case RELEASE:
			strcpy(q->name, "output_fence");
			break;
		case RETIRE:
			strcpy(q->name, scenario == NO_RETIRE_PROP ? "retire_fence" : "RETIRE_FENCE");
			break;
		default:
			abort();
		}
		return 0;
	}
	case DRM_IOCTL_MODE_ATOMIC:
		return commit(arg);
	default:
		/* This catches WAIT_VBLANK, PAGE_FLIP and any unrelated ioctl. */
		abort();
	}
}

static int synth_poll(struct pollfd *q, nfds_t n, int ms)
{
	assert(n == 2 && ms == (s.step ? 1875 : 2000) && s.step <= 1);
	for (int i = 0; i < 2; ++i) {
		assert(s.live[i] && q[i].fd == (s.ready[i] ? -1 : fd_for(i)));
		assert(q[i].events == POLLIN);
		q[i].revents = 0;
	}
	s.poll_calls++;
	int first = !s.step++;
	s.t += 0.125;
	if ((scenario == INTERRUPTED || scenario == EINTR_EXPIRED) && first) {
		if (scenario == EINTR_EXPIRED)
			s.t += 2;
		errno = EINTR;
		return -1;
	}
	if (scenario == FAILED_POLL) {
		errno = EIO;
		return -1;
	}
	if (scenario == TO_BOTH || (scenario == TO_LAST && s.requested == N) ||
	    (!first && (scenario == TO_RELEASE || scenario == TO_RETIRE)))
		return 0;
	if (scenario == LATE_POLL)
		s.t += 2;
	for (int i = 0; i < 2; ++i) {
		if (s.ready[i] || (first && i && (scenario == RELEASE_FIRST || scenario == TO_RETIRE)) ||
		    (first && !i && (scenario == RETIRE_FIRST || scenario == TO_RELEASE)))
			continue;
		q[i].revents = POLLIN;
		s.ready[i] = 1;
	}
	if (scenario == HUP)
		q[0].revents |= POLLHUP;
	if (scenario == INVALID_FD)
		q[1].revents = POLLNVAL;
	return !!q[0].revents + !!q[1].revents;
}

static int synth_close(int fd)
{
	int i = fd == fd_for(1);
	assert(fd == fd_for(i) && s.live[i]);
	s.live[i] = 0;
	s.closed++;
	return scenario == (i ? BAD_CLOSE_LAST : BAD_CLOSE_FIRST) ? -1 : 0;
}

int main(void)
{
	/* Use the real property reader without invoking either standard entry. */
	(void)atomic_mode;
	(void)atomic_update;
	for (scenario = BOTH; scenario < CASES; scenario++) {
		struct private_path path;
		screen = (struct atomic_display) {
			.crtc = scenario == NO_CRTC ? 0 : CRTC,
			.plane = scenario == NO_PLANE ? 0 : PLANE,
			.fb = scenario == NO_FB ? 0 : FB_ID,
			.out_fence = STANDARD, .commits = 480, .sync_ok = 480,
			.signaled_ns = 1000000000ULL,
		};
		struct atomic_display original = screen;
		memset(&s, 0, sizeof(s));
		int rc = private_prepare(&path, scenario == NO_CARD ? -1 : CARD,
					 scenario == NO_CONNECTOR ? 0 : PANEL);
		assert(!s.opened && !s.closed && !s.requested);
		int good = scenario <= EQUAL_TS;
		int prep_fail = scenario >= NO_PLANE && scenario <= BAD_GET;
		assert(rc == prep_fail && path.pairs == 0 && path.commits == 0);
		if (scenario >= NO_PLANE && scenario <= NO_CARD)
			assert(!s.objects);
		if (scenario == BAD_TARGET)
			rc = private_update(&path, CARD, 0);
		for (unsigned int frame = 1; !rc && frame <= N; frame++) {
			rc = private_update(&path, CARD, FB + (frame & 1));
			assert(s.requested == frame && !s.live[0] && !s.live[1] && s.closed == s.opened);
			assert(path.commits == s.accepted && path.pairs == frame - !!rc);
		}
		int timeout = (scenario >= TO_RELEASE && scenario <= EINTR_EXPIRED) ||
			      scenario == LATE_INFO || scenario == LATE_SUBMIT;
		int uncertain = scenario == STALE_RELEASE || scenario == STALE_RETIRE;
		assert(rc == (good ? 0 : timeout ? 124 : uncertain ? PRIVATE_TIME_UNCERTAIN : 1));
		assert(!memcmp(&screen, &original, sizeof(screen)));
		assert(s.requested == (prep_fail || scenario == BAD_TARGET ? 0 : good || scenario == TO_LAST ? N :
		       scenario == STALE_RELEASE || scenario == STALE_RETIRE ? 2 : 1));
		if (good) {
			assert(path.pairs == N && path.commits == path.pairs);
			assert(s.queries[0] == N && s.queries[1] == N && s.closed == 2 * N);
		}
		if (scenario >= REJECT && scenario <= LATE_SUBMIT)
			assert(!s.poll_calls);
		if (scenario == TO_LAST)
			assert(path.pairs == N - 1 && s.closed == 2 * N);
	}
	printf("PASS %u private KMS cases, %u updates and %u closed sync files per clean run\n",
	       (unsigned)CASES, (unsigned)N, 2U * N);
	return 0;
}
