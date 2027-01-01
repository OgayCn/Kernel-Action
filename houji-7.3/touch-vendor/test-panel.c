// SPDX-License-Identifier: GPL-2.0-only
/* Host-side model with a deterministic event queue. No device or input data. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#define HOUJI_PANEL_TEST
#define container_of(ptr, type, member) ((type *)((char *)(ptr) - offsetof(type, member)))
struct device { int result; bool enabled; };
struct drm_panel_follower;
struct drm_panel_follower_funcs {
	int (*panel_enabled)(struct drm_panel_follower *);
	int (*panel_disabling)(struct drm_panel_follower *);
};
struct drm_panel_follower { const struct drm_panel_follower_funcs *funcs; };
struct mutex { bool live, held; };
struct work_struct { void (*fn)(struct work_struct *); bool queued; };
static void mutex_init(struct mutex *m) { assert(!m->live); m->live = true; }
static void mutex_lock(struct mutex *m) { assert(m->live && !m->held); m->held = true; }
static void mutex_unlock(struct mutex *m) { assert(m->held); m->held = false; }
static void mutex_destroy(struct mutex *m) { assert(m->live && !m->held); m->live = false; }
#define INIT_WORK(w, f) (*(w) = (struct work_struct){ .fn = (f) })
static void schedule_work(struct work_struct *w) { w->queued = true; }
static bool drm_locked, active;
static void cancel_work_sync(struct work_struct *w)
{
	assert(!drm_locked && !active);
	w->queued = false;
}
static void emit(struct drm_panel_follower *f, bool awake)
{
	assert(active && !drm_locked);
	drm_locked = true;
	assert(!(awake ? f->funcs->panel_enabled(f) : f->funcs->panel_disabling(f)));
	drm_locked = false;
}
static int drm_panel_add_follower(struct device *d, struct drm_panel_follower *f)
{
	assert(!active);
	if (d->result)
		return d->result;
	active = true;
	if (d->enabled)
		emit(f, true);
	return 0;
}
static void drm_panel_remove_follower(struct drm_panel_follower *f)
{
	emit(f, false);
	active = false;
}
#include "houji-panel.h"

static unsigned int calls;
static bool state, reenter;
static struct houji_panel_link link;
static void notify(bool awake)
{
	assert(active && !drm_locked && !link.lock.held);
	calls++;
	state = awake;
	if (reenter) {
		reenter = false;
		emit(&link.follower, !awake);
	}
}
static void dispatch(void)
{
	if (link.update.queued) {
		link.update.queued = false;
		link.update.fn(&link.update);
	}
}

int main(void)
{
	struct device dev = {0};
	assert(houji_panel_attach(&link, NULL, notify) == -EINVAL);
	assert(houji_panel_attach(&link, &dev, NULL) == -EINVAL);
	for (int err = 1; err <= 517; err++) {
		dev.result = -err;
		assert(houji_panel_attach(&link, &dev, notify) == -err);
		houji_panel_start(&link);
		houji_panel_detach(&link);
		assert(!active && !link.lock.live && !calls);
	}
	dev.result = 0;
	for (unsigned int i = 0; i < 65536; i++) {
		dev.enabled = i & 1;
		unsigned int old = calls;
		assert(!houji_panel_attach(&link, &dev, notify));
		assert(houji_panel_attach(&link, &dev, notify) == -EINVAL);
		bool pending = dev.enabled, expected = dev.enabled;
		for (unsigned int bit = 1; bit < 16; bit += 3) {
			if (bit == 4)
				houji_panel_start(&link);
			if (i & (1U << bit)) {
				expected = i & (2U << bit);
				emit(&link.follower, expected);
				pending = true;
			}
			if (i & (4U << bit)) {
				dispatch();
				if (bit >= 4 && pending) {
					assert(state == expected);
					old++;
					pending = false;
				}
				assert(calls == old);
			}
		}
		houji_panel_detach(&link);
		houji_panel_detach(&link);
		dispatch();
		assert(!link.update.queued && calls == old && !active && !link.lock.live);
	}
	dev.enabled = true;
	assert(!houji_panel_attach(&link, &dev, notify));
	houji_panel_start(&link);
	reenter = true;
	dispatch();
	assert(state && link.update.queued);
	dispatch();
	assert(!state && !link.update.queued);
	houji_panel_detach(&link);
	puts("PASS 517 attach errors, 65536 interleavings, reentrant update and teardown");
}
