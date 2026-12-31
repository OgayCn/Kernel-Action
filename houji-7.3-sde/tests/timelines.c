// SPDX-License-Identifier: GPL-2.0-only
/* Replay the driver functions with independent counters and simulated locks. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint32_t u32;
typedef uint64_t ktime_t;
struct sde_hw_ctl { int dummy; };
enum sde_fence_event { SDE_FENCE_SIGNAL, SDE_FENCE_RESET_TIMELINE, SDE_FENCE_SIGNAL_ERROR };
struct sde_fence_context { u32 drm_id, commit_count, done_count, signal_error_count, reset_count; int lock; };
struct drm_connector;
struct drm_device { struct { int connection_mutex; } mode_config; struct drm_connector *list[4]; };
struct drm_crtc { struct drm_device *dev; struct { u32 id; } base; };
struct sde_crtc { struct drm_crtc base; struct sde_fence_context *output_fence; };
struct binding { struct drm_crtc *crtc; };
struct drm_connector {
	struct { u32 id; } base;
	struct binding *state;
	int connector_type;
	struct sde_fence_context *retire_fence;
};
struct drm_connector_list_iter { struct drm_device *dev; int i; };
struct seq_file { void *private; char buf[512]; };
static int interrupted, modeset, spin, iterating, signalled, failed;
#define IS_ERR_OR_NULL(x) (!(x))
#define SDE_ERROR(...) ((void)0)
#define SDE_DEBUG(...) ((void)0)
#define SDE_EVT32(...) ((void)0)
#define _reset_hw_fence_timeline(...) ((void)0)
#define _sde_fence_trigger(ctx,error,ts) do { assert(!spin); signalled++; failed += error; } while (0)
#define DRM_MODE_CONNECTOR_DSI 16
#define to_sde_connector(c) (c)
#define spin_lock_irqsave(p,f) do { assert(!spin && !*(p)); (f) = 1; ++*(p); spin++; } while (0)
#define spin_unlock_irqrestore(p,f) do { assert(spin && *(p) && (f)); --*(p); spin--; } while (0)
#define seq_printf(s,...) do { assert(!modeset && !spin && !iterating); \
	snprintf((s)->buf + strlen((s)->buf), sizeof((s)->buf) - strlen((s)->buf), __VA_ARGS__); } while (0)
#define drm_modeset_lock_single_interruptible(p) (interrupted ? -EINTR : (modeset++, 0))
#define drm_modeset_unlock(p) do { assert(modeset && !iterating && !spin); --modeset; } while (0)
#define drm_connector_list_iter_begin(d,it) do { assert(modeset); iterating++; (it)->dev = (d); } while (0)
#define drm_for_each_connector_iter(c,it) \
	for ((it)->i = 0; ((c) = (it)->dev->list[(it)->i]); ++(it)->i)
#define drm_connector_list_iter_end(it) do { assert(iterating); --iterating; } while (0)
#include "timelines.inc"

static void check(struct seq_file *s, int expected)
{
	s->buf[0] = 0;
	assert(sde_cmd_timelines_show(s, NULL) == expected);
	assert(!modeset && !spin && !iterating);
	assert(!expected || !s->buf[0]);
}

int main(void)
{
	struct sde_fence_context rel = { .drm_id = 37, .commit_count = 5, .done_count = 3 };
	struct sde_fence_context ret = { .drm_id = 52, .commit_count = 100, .done_count = 96 };
	struct drm_device dev = { 0 };
	struct sde_crtc sc = { .base = { &dev, { 37 } }, .output_fence = &rel };
	struct binding live = { &sc.base };
	struct drm_connector dsi = { { 52 }, &live, DRM_MODE_CONNECTOR_DSI, &ret };
	struct drm_connector second = dsi;
	struct seq_file s = { .private = &sc };
	interrupted = 1;
	check(&s, -EINTR);
	interrupted = 0;
	check(&s, -ENODEV);
	dev.list[0] = &dsi;
	check(&s, 0);
	assert(!strcmp(s.buf, "release_id=37 release_commit=5 release_done=3 release_error=0 release_reset=0\n"
			      "retire_id=52 retire_commit=100 retire_done=96 retire_error=0 retire_reset=0\n"));
	dev.list[1] = &second;
	check(&s, -ENODEV);
	second.state = NULL;
	check(&s, 0);
	dsi.connector_type = 2;
	check(&s, -ENODEV);
	dsi.connector_type = DRM_MODE_CONNECTOR_DSI;
	dsi.base.id++;
	check(&s, -ENODEV);
	dsi.base.id--;
	sc.output_fence = NULL;
	check(&s, -ENODEV);
	sc.output_fence = &rel;
	dsi.retire_fence = NULL;
	check(&s, -ENODEV);
	dsi.retire_fence = &ret;
	sde_fence_signal(&rel, 0, SDE_FENCE_SIGNAL, NULL);
	sde_fence_signal(&rel, 0, SDE_FENCE_SIGNAL_ERROR, NULL);
	sde_fence_signal(&rel, 0, SDE_FENCE_SIGNAL_ERROR, NULL);
	sde_fence_signal(&ret, 0, SDE_FENCE_RESET_TIMELINE, NULL);
	sde_fence_signal(&ret, 0, SDE_FENCE_RESET_TIMELINE, NULL);
	assert(signalled == 3 && failed == 1);
	check(&s, 0);
	assert(!strcmp(s.buf, "release_id=37 release_commit=5 release_done=5 release_error=2 release_reset=0\n"
			      "retire_id=52 retire_commit=100 retire_done=100 retire_error=0 retire_reset=2\n"));
	rel.commit_count = 0;
	rel.done_count = rel.reset_count = rel.signal_error_count = UINT32_MAX;
	sde_fence_signal(&rel, 0, SDE_FENCE_SIGNAL_ERROR, NULL);
	sde_fence_signal(&rel, 0, SDE_FENCE_RESET_TIMELINE, NULL);
	assert(!rel.done_count && !rel.reset_count && !rel.signal_error_count);
	assert(signalled == 4 && failed == 2);
	puts("PASS paired timeline snapshots, signal errors, resets, locking and wrap");
	return 0;
}
