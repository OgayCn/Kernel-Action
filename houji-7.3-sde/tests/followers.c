// SPDX-License-Identifier: GPL-2.0-only
/* One simulated device pair. All panel decisions come from the compiled drivers. */
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <errno.h>
#define HOUJI_PANEL_TEST
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
struct device { int refs; };
struct mutex { bool live, held; };
struct work_struct { bool pending; void (*run)(struct work_struct *); };
static void mutex_init(struct mutex *m) { assert(!m->live); m->live = true; }
static void mutex_lock(struct mutex *m) { assert(m->live && !m->held); m->held = true; }
static void mutex_unlock(struct mutex *m) { assert(m->held); m->held = false; }
static void mutex_destroy(struct mutex *m) { assert(m->live && !m->held); m->live = false; }
#define INIT_WORK(w, f) (*(w) = (struct work_struct){ .run = f })
#define schedule_work(w) ((w)->pending = true)
#define cancel_work_sync(w) ((w)->pending = false)
struct drm_panel;
struct drm_panel_follower;
struct drm_panel_follower_funcs {
	int (*panel_prepared)(struct drm_panel_follower *);
	int (*panel_enabled)(struct drm_panel_follower *);
	int (*panel_disabling)(struct drm_panel_follower *);
	int (*panel_unpreparing)(struct drm_panel_follower *);
};
struct drm_panel_follower {
	const struct drm_panel_follower_funcs *funcs;
	struct drm_panel *panel;
	int list;
};
struct drm_panel_funcs {
	int (*prepare)(struct drm_panel *);
	int (*enable)(struct drm_panel *);
	int (*disable)(struct drm_panel *);
	int (*unprepare)(struct drm_panel *);
};
struct drm_panel {
	struct mutex follower_lock;
	struct drm_panel_follower *followers;
	const struct drm_panel_funcs *funcs;
	struct device *dev;
	bool prepared, enabled;
	void *backlight;
	int refs;
};
struct dsi_panel { struct drm_panel drm_panel; bool panel_initialized; };
struct dsi_display { struct dsi_panel *panel; bool poms_pending, trusted_vm_env; };
static struct device dsi, spi;
static struct dsi_panel panel;
static struct drm_panel *find_panel_by_dev(struct device *dev)
{
	assert(dev == &spi);
	panel.drm_panel.refs++;
	return &panel.drm_panel;
}
static void drm_panel_put(struct drm_panel *p) { assert(p->refs-- == 1); }
static void get_device(struct device *d) { assert(d == &dsi && !d->refs++); }
static void put_device(struct device *d) { assert(d == &dsi && d->refs-- == 1); }
#define IS_ERR(p) (!(p))
#define PTR_ERR(p) (-ENODEV)
#define list_for_each_entry(f, head, field) for (f = *(head); f; f = NULL)
#define list_add_tail(item, head) do { assert(!*(head)); *(head) = container_of(item, struct drm_panel_follower, list); } while (0)
#define list_del_init(item) do { assert(item == &panel->followers->list); panel->followers = NULL; } while (0)
#define dev_info(...) assert(0)
#define dev_warn(...) assert(0)
#define DRM_DEV_INFO(...) assert(0)
#define backlight_disable(b) (assert(!(b)), 0)
#define backlight_enable(b) (assert(!(b)), 0)
#include "follow.inc"
#include "houji-panel.h"

static struct houji_panel_link link;
static int count;
static bool last;
static void update(bool awake)
{
	assert(!panel.drm_panel.follower_lock.held && !link.lock.held);
	count++;
	last = awake;
}
static void drain(int expected)
{
	if (link.update.pending) {
		link.update.pending = false;
		link.update.run(&link.update);
	}
	assert(count == expected);
}
int main(void)
{
	const struct drm_panel_funcs empty = {0};
	struct drm_panel *p = &panel.drm_panel;
	struct dsi_display d = { .panel = &panel };
	p->dev = &dsi;
	p->funcs = &empty;
	mutex_init(&p->follower_lock);
	for (int late = 0; late < 2; late++) {
		count = 0;
		if (!late)
			assert(!houji_panel_attach(&link, &spi, update));
		houji_panel_followers_commit(&d, 0);
		assert(!p->enabled);
		panel.panel_initialized = true;
		d.trusted_vm_env = true;
		houji_panel_followers_ready(&d);
		houji_panel_followers_commit(&d, 0);
		assert(!p->prepared && !p->enabled);
		d.trusted_vm_env = false;
		houji_panel_followers_ready(&d);
		houji_panel_followers_commit(&d, -EIO);
		assert(p->prepared && !p->enabled);
		houji_panel_followers_stop(&d);
		assert(!p->prepared && !p->enabled);
		houji_panel_followers_ready(&d);
		houji_panel_followers_commit(&d, 0);
		if (late)
			assert(!houji_panel_attach(&link, &spi, update));
		drain(0);
		houji_panel_start(&link);
		drain(1);
		assert(last);
		d.poms_pending = true;
		houji_panel_followers_stop(&d);
		houji_panel_followers_ready(&d);
		houji_panel_followers_commit(&d, 0);
		assert(p->prepared && p->enabled && last);
		drain(1);
		d.poms_pending = false;
		houji_panel_followers_stop(&d);
		houji_panel_followers_stop(&d);
		drain(2);
		assert(!last && !p->enabled && !p->prepared);
		houji_panel_followers_ready(&d);
		houji_panel_followers_commit(&d, 0);
		drain(3);
		assert(last);
		if (!late) {
			houji_panel_followers_off(&panel);
			drain(4);
			assert(!last);
		}
		houji_panel_detach(&link);
		houji_panel_followers_off(&panel);
		drain(late ? 3 : 4);
		assert(!p->followers && !p->refs && !dsi.refs);
		panel.panel_initialized = false;
	}
	mutex_destroy(&p->follower_lock);
	puts("PASS 7.3 DRM and touch: early/late attach, failure, mode switch, blank, wake and both teardown orders");
	return 0;
}
