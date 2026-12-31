// SPDX-License-Identifier: GPL-2.0-only
/* CPU-only replay. A delayed DRM worker and a hardware counter are distinct. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint32_t u32;
typedef uint64_t u64, ktime_t;
enum sde_intf_mode { INTF_MODE_NONE, INTF_MODE_CMD, INTF_MODE_VIDEO, INTF_MODE_WB_BLOCK, INTF_MODE_WB_LINE };
struct drm_file { int id; };
struct drm_pending_vblank_event {
	struct { struct drm_file *file_priv; } base;
	unsigned pipe, sends;
	u64 seq, time;
};
struct drm_vblank_crtc { u32 last, inmodeset, framedur_ns, hw; u64 time, timestamp, count; };
struct drm_device {
	bool vblank_disable_immediate;
	int event_lock, vblank_time_lock;
	struct drm_vblank_crtc v[5];
};
struct drm_crtc_state { bool active; struct drm_pending_vblank_event *event; };
struct sde_crtc { struct drm_pending_vblank_event *event; u32 flip_samples; };
struct drm_crtc {
	struct { unsigned id; } base;
	struct drm_device *dev;
	struct drm_crtc_state *state;
	struct sde_crtc sde;
	unsigned pipe, refs, attempts, puts;
	enum sde_intf_mode mode;
	bool fail;
};
struct drm_atomic_state { struct drm_crtc *crtcs[5]; };
struct msm_kms_state { struct drm_atomic_state base; u32 flip_vblank_mask; };

#define for_each_old_crtc_in_state(s, c, o, i) \
	for ((i) = 0; (i) < 5; (i)++) \
		if (((c) = (s)->crtcs[i]) && ((o) = (c)->state))
#define to_kms_state(s) ((struct msm_kms_state *)(s))
#define to_sde_crtc(c) (&(c)->sde)
#define sde_crtc_get_intf_mode(c, s) ((c)->mode)
#define drm_crtc_mask(c) (1U << (c)->pipe)
#define drm_crtc_index(c) ((c)->pipe)
#define drm_dev_has_vblank(d) true
#define drm_max_vblank_count(d, p) 0x7fffffffU
#define drm_vblank_crtc(d, p) (&(d)->v[p])
#define drm_vblank_count(d, p) ((d)->v[p].count)
#define drm_WARN_ONCE(...) ((void)0)
#define drm_WARN_ON_ONCE(d, bad) assert(!(bad))
#define drm_dbg_vbl(...) ((void)0)
#define ktime_to_ns(ns) (ns)
#define ktime_sub(a, b) ((a) - (b))
#define ktime_get() 0
#define DIV_ROUND_CLOSEST_ULL(x, y) (((x) + (y)/2)/(y))
#define spin_lock_irqsave(l, f) do { assert(!*(l)); *(l) = 1; (f) = 42; } while (0)
#define spin_unlock_irqrestore(l, f) do { assert(*(l) && (f) == 42); *(l) = 0; } while (0)
#define DRM_DEBUG_VBL(...) ((void)0)
#define SDE_EVT32_VERBOSE(...) ((void)0)
#define pr_err_ratelimited(...) ((void)0)
#define pr_info(fmt, ...) do { if (0) printf(fmt, __VA_ARGS__); } while (0)

static int drm_crtc_vblank_get(struct drm_crtc *c)
{
	c->attempts++;
	if (c->fail)
		return -1;
	c->refs++;
	return 0;
}
static void drm_crtc_vblank_put(struct drm_crtc *c)
{
	assert(c->refs);
	c->refs--;
	c->puts++;
}
static bool get_vblank_counter_and_timestamp(struct drm_device *d, unsigned i, u32 *n, u64 *t, bool irq)
{
	*n = d->v[i].hw;
	*t = d->v[i].timestamp;
	return true;
}
static void store_vblank(struct drm_device *d, unsigned i, u32 diff, u64 t, u32 n)
{
	d->v[i].time = t;
	d->v[i].count += diff;
	d->v[i].last = n;
}
static u64 drm_vblank_count_and_time(struct drm_device *d, unsigned i, u64 *t)
{
	assert(d->event_lock && !d->vblank_time_lock);
	*t = d->v[i].time;
	return d->v[i].count;
}
static void send_vblank_event(struct drm_device *d, struct drm_pending_vblank_event *e, u64 n, u64 t)
{
	assert(d->event_lock && !e->sends);
	e->sends++;
	e->seq = n;
	e->time = t;
}
#include "flip.inc"

static void run_stream(bool fixed, u32 hw, unsigned workers)
{
	struct drm_device dev = { .vblank_disable_immediate = true };
	struct drm_pending_vblank_event event = { 0 };
	struct drm_crtc_state cs = { true, &event };
	struct drm_crtc c = { .dev = &dev, .state = &cs, .mode = INTF_MODE_CMD };
	struct msm_kms_state state = { .base.crtcs = { &c } };
	struct drm_vblank_crtc *v = dev.v;
	u64 last = 0, time = 0;
	int repeats = 0;

	*v = (struct drm_vblank_crtc){ .count = 364, .last = hw, .hw = hw, .timestamp = 7, .time = 7 };
	for (int i = 0; i < 240; i++) {
		event = (struct drm_pending_vblank_event){ 0 };
		cs.event = &event;
		if (fixed)
			sde_kms_flip_vblank_get(&state.base, &c);
		assert(c.refs == fixed);
		/* The first completion can carry the current vblank. Model
		 * one last interrupt after the initial WAIT drops its ref. */
		if (i) {
			v->hw = (v->hw + 1) & 0x7fffffff;
			v->timestamp += 8333333;
		}
		if (i == 1 || (fixed && (workers & (1U << (i % 4)))))
			drm_update_vblank_count(&dev, 0, true);
		c.sde.event = cs.event;
		cs.event = NULL;
		if (fixed)
			sde_crtc_complete_flip(&c, NULL);
		else {
			dev.event_lock = 1;
			drm_crtc_send_vblank_event(&c, &event);
			dev.event_lock = 0;
		}
		assert(event.sends == 1);
		if (i && event.seq == last && event.time == time)
			repeats++;
		if (fixed) {
			assert(event.seq == 364U + i && event.time == v->timestamp);
			drm_update_vblank_count(&dev, 0, true);
			assert(v->count == event.seq);
			sde_kms_flip_vblank_put(&state.base);
		}
		assert(!c.refs && !state.flip_vblank_mask);
		last = event.seq;
		time = event.time;
	}
	assert(repeats == (fixed ? 0 : 238));
	if (!fixed)
		assert(last == 365);
	v->hw = (v->hw + 2) & 0x7fffffff;
	v->timestamp += 16666666;
	drm_update_vblank_count(&dev, 0, false);
	assert(v->count - 364 == 241);
}

int main(void)
{
	struct drm_device d = { .vblank_disable_immediate = true };
	struct drm_file owner, other;
	struct drm_pending_vblank_event e = { .base.file_priv = &owner };
	struct drm_crtc_state cs[5] = { 0 };
	struct drm_crtc c[5] = { 0 };
	struct msm_kms_state state = { 0 };

	run_stream(false, 364, 0);
	for (unsigned i = 0; i < 16; i++)
		run_stream(true, 0x7ffffffe, i);
	for (int i = 0; i < 5; i++) {
		cs[i].event = &e;
		cs[i].active = true;
		c[i] = (struct drm_crtc){ .dev = &d, .pipe = i, .state = &cs[i], .mode = i };
		state.base.crtcs[i] = &c[i];
		sde_kms_flip_vblank_get(&state.base, &c[i]);
		sde_kms_flip_vblank_get(&state.base, &c[i]);
	}
	assert(state.flip_vblank_mask == 6);
	c[1].sde.event = &e;
	d.v[1].hw = 99;
	sde_crtc_complete_flip(&c[1], &other);
	assert(!e.sends && c[1].sde.event == &e);
	sde_crtc_complete_flip(&c[1], &owner);
	sde_crtc_complete_flip(&c[1], NULL);
	assert(e.sends == 1 && !d.v[1].count && !c[1].sde.event);
	cs[1].active = false;
	cs[2].event = NULL; /* no completion, e.g. failed encoder wait */
	sde_kms_flip_vblank_put(&state.base);
	sde_kms_flip_vblank_put(&state.base);
	for (int i = 0; i < 5; i++) {
		assert(!c[i].refs && c[i].puts == (i == 1 || i == 2));
		sde_kms_flip_vblank_get(&state.base, &c[i]);
	}
	assert(!state.flip_vblank_mask);
	cs[1].active = true;
	c[1].fail = true;
	sde_kms_flip_vblank_get(&state.base, &c[1]);
	sde_kms_flip_vblank_put(&state.base);
	assert(!state.flip_vblank_mask && c[1].attempts == 2 && c[1].puts == 1);
	puts("PASS B26 model: +241 with 238 repeated pairs; 16 x 240 flips with delayed IRQ workers and wrap");
	puts("PASS vblank refs: two CRTCs, duplicate get, preclose, failed wait/get, no event, disabled and WB");
	return 0;
}
