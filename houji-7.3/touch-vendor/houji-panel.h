/* SPDX-License-Identifier: GPL-2.0-only */
/* Embedded in the touch client. The caller serializes attach, start and detach. */
#ifndef HOUJI_TOUCH_PANEL_H
#define HOUJI_TOUCH_PANEL_H

#ifndef HOUJI_PANEL_TEST
#include <drm/drm_panel.h>
#include <linux/mutex.h>
#include <linux/workqueue.h>
#endif

struct houji_panel_link {
	struct drm_panel_follower follower;
	struct work_struct update;
	struct mutex lock;
	void (*set_awake)(bool awake);
	bool attached;
	bool running;
	bool changed;
	bool awake;
};

static void houji_panel_work(struct work_struct *work)
{
	struct houji_panel_link *link = container_of(work, struct houji_panel_link, update);
	bool awake;

	mutex_lock(&link->lock);
	if (!link->running || !link->changed) {
		mutex_unlock(&link->lock);
		return;
	}
	awake = link->awake;
	link->changed = false;
	mutex_unlock(&link->lock);
	link->set_awake(awake);
}

/* DRM holds follower_lock here. Never wait for touch I/O or flush work under it. */
static int houji_panel_event(struct drm_panel_follower *f, bool awake)
{
	struct houji_panel_link *link = container_of(f, struct houji_panel_link, follower);

	mutex_lock(&link->lock);
	link->awake = awake;
	link->changed = true;
	if (link->running)
		schedule_work(&link->update);
	mutex_unlock(&link->lock);
	return 0;
}

static int houji_panel_enabled(struct drm_panel_follower *f)
{
	return houji_panel_event(f, true);
}

static int houji_panel_disabling(struct drm_panel_follower *f)
{
	return houji_panel_event(f, false);
}

static const struct drm_panel_follower_funcs houji_panel_ops = {
	.panel_enabled = houji_panel_enabled,
	.panel_disabling = houji_panel_disabling,
};

/* A zeroed link, and the SPI device carrying the panel phandle, are required. */
static inline int houji_panel_attach(struct houji_panel_link *link, struct device *dev,
			      void (*set_awake)(bool))
{
	int ret;

	if (!dev || !set_awake || link->attached)
		return -EINVAL;
	mutex_init(&link->lock);
	INIT_WORK(&link->update, houji_panel_work);
	link->running = false;
	link->changed = false;
	link->set_awake = set_awake;
	link->follower.funcs = &houji_panel_ops;
	/* The panel can already be enabled. Save the callback until probe commits. */
	ret = drm_panel_add_follower(dev, &link->follower);
	if (ret) {
		mutex_destroy(&link->lock);
		return ret;
	}
	link->attached = true;
	return 0;
}

static inline void houji_panel_start(struct houji_panel_link *link)
{
	if (!link->attached)
		return;
	mutex_lock(&link->lock);
	link->running = true;
	if (link->changed)
		schedule_work(&link->update);
	mutex_unlock(&link->lock);
}

static inline void houji_panel_detach(struct houji_panel_link *link)
{
	if (!link->attached)
		return;
	mutex_lock(&link->lock);
	link->running = false;
	mutex_unlock(&link->lock);
	/* Removal can invoke panel_disabling, even without a real blank event. */
	drm_panel_remove_follower(&link->follower);
	cancel_work_sync(&link->update);
	mutex_destroy(&link->lock);
	link->attached = false;
}

#endif
