// SPDX-License-Identifier: GPL-2.0-only
/* Use the real command-mode helpers, inject RD before, during or after WR wait. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint32_t u32;
typedef uint64_t ktime_t;
struct drm_pending_vblank_event {
	struct { void *file_priv; } base;
	struct { struct { int type; } base; } event;
};
struct drm_crtc_state { bool active; struct drm_pending_vblank_event *event; };
struct drm_device { bool vblank_disable_immediate; int event_lock; };
struct drm_crtc { struct drm_device *dev; struct drm_crtc_state *state; };
struct drm_encoder { struct drm_crtc *crtc; };
struct drm_connector { int connector_type; };
struct sde_encoder_phys {
	struct drm_encoder *parent;
	struct drm_connector *connector;
	int *enc_spinlock;
	bool in_clone_mode, slave;
	u32 vsync_cnt;
};
struct sde_encoder_phys_cmd {
	struct sde_encoder_phys base;
	bool wr_ptr_wait_success, flip_rd_pending;
	struct { struct { bool enable; } cfg; } autorefresh;
	int pending_vblank_wq;
	u32 flip_rd_start, flip_rd_samples, flip_rd_waits, flip_rd_timeouts, flip_rd_max_us;
};

enum { DRM_EVENT_FLIP_COMPLETE = 2, DRM_MODE_CONNECTOR_DSI = 16 };
enum { RD_FIRST, IN_WAIT, ON_ENTRY, MISSING };
static int locks, waited, scenario, warnings, prints;
static u32 *hw;
static ktime_t clock_us;
#define atomic_read(a) (*(a))
#define ktime_get() clock_us
#define ktime_us_delta(b, a) ((b) - (a))
#define ms_to_ktime(x) (1000 * (x))
#define pr_info(...) prints++
#define pr_err_ratelimited(...) warnings++
#define sde_encoder_phys_cmd_is_master(p) (!(p)->slave)
#define spin_lock_irqsave(p, f) do { assert(!locks && !*(p)); locks++; ++*(p); (f) = 1; } while (0)
#define spin_unlock_irqrestore(p, f) do { assert(locks == 1 && *(p) && (f)); locks--; --*(p); } while (0)
static int inject(int *queue, int budget)
{
	assert(!locks && queue && !waited++ && budget == 3000);
	if (scenario == MISSING) {
		clock_us += budget;
		return -62;
	}
	assert(scenario == IN_WAIT);
	clock_us += 84;
	++*hw;
	return 0;
}
#define wait_event_hrtimeout(q, condition, limit) ({ \
	if (scenario == ON_ENTRY) ++*hw; \
	int ret_ = (condition) ? 0 : inject(&(q), (limit)); \
	assert(ret_ || (condition)); \
	ret_; \
})
#include "pair.inc"

static struct drm_pending_vblank_event event = {
	.base.file_priv = &event, .event.base.type = DRM_EVENT_FLIP_COMPLETE,
};
static struct drm_crtc_state state = { true, &event };
static struct drm_device dev = { .vblank_disable_immediate = true };
static struct drm_crtc crtc = { &dev, &state };
static struct drm_encoder enc = { &crtc };
static struct drm_connector conn = { DRM_MODE_CONNECTOR_DSI };
static int guard;
static struct sde_encoder_phys_cmd cmd = {
	.base = { .parent = &enc, .connector = &conn, .enc_spinlock = &guard },
	.wr_ptr_wait_success = true,
};

static void run_round(bool pair)
{
	/* One compatible schedule, not a reconstruction of the device IRQs.
	 * Preserve a real skipped interval as well as all eight observed samples.
	 */
	u32 last = 0, dist[3] = {0}, base = 364;
	const u32 sampled[] = {365,366,366,367,424,484,545,605};
	unsigned int samples = 0;

	*hw = base;
	for (unsigned int n = 1; n <= 240; ++n) {
		u32 actual = base + n + (n >= 135);
		u32 sent;
		bool late = n == 4 || (n % 5 == 3 && n <= 213);

		waited = 0;
		scenario = late ? IN_WAIT : RD_FIRST;
		state.event = &event;
		sde_cmd_flip_arm(&cmd, 0);
		assert(cmd.flip_rd_pending && cmd.flip_rd_start == *hw);
		state.event = NULL;
		*hw = actual - late;
		if (pair) {
			sde_cmd_flip_pair(&cmd, 0);
			assert(waited == late && *hw == actual);
		} else if (n <= 4 || !(n % 60)) {
			assert(sampled[samples++] == *hw);
		}
		sent = *hw;
		if (last) {
			assert(sent - last < 3);
			dist[sent - last]++;
		}
		last = sent;
		*hw = actual;
	}
	assert(*hw - base == 241);
	if (pair) {
		assert(!dist[0] && dist[1] == 238 && dist[2] == 1);
		assert(cmd.flip_rd_samples == 240 && cmd.flip_rd_waits == 44);
		assert(cmd.flip_rd_max_us == 84 && !cmd.flip_rd_timeouts && prints == 8);
	} else {
		assert(samples == 8 && dist[0] == 43 && dist[1] == 152 && dist[2] == 44);
	}
}

#define EXCLUDE(field, val) do { \
	__typeof__(field) prev = field; field = val; \
	cmd.flip_rd_pending = true; sde_cmd_flip_arm(&cmd, 0); \
	assert(!cmd.flip_rd_pending); field = prev; \
} while (0)
int main(void)
{
	hw = &cmd.base.vsync_cnt;
	run_round(false);
	run_round(true);
	puts("PASS RD model: all 8 B28 samples and 43/152/44, paired 0/238/1 with actual gap");
	state.event = &event;
	EXCLUDE(enc.crtc, NULL);
	EXCLUDE(crtc.state, NULL);
	EXCLUDE(state.active, false);
	EXCLUDE(dev.vblank_disable_immediate, false);
	EXCLUDE(state.event, NULL);
	EXCLUDE(event.base.file_priv, NULL);
	EXCLUDE(event.event.base.type, 1);
	EXCLUDE(cmd.base.connector, NULL);
	EXCLUDE(conn.connector_type, 0);
	EXCLUDE(cmd.base.in_clone_mode, true);
	EXCLUDE(cmd.base.slave, true);
	sde_cmd_flip_arm(&cmd, 1);
	assert(!cmd.flip_rd_pending);
	waited = 0;
	for (int i = 0; i < 3; i++) {
		sde_cmd_flip_arm(&cmd, 0);
		cmd.autorefresh.cfg.enable = i == 1;
		cmd.wr_ptr_wait_success = i != 2;
		sde_cmd_flip_pair(&cmd, i == 0 ? -110 : 0);
		assert(!cmd.flip_rd_pending && !waited && cmd.flip_rd_samples == 240);
	}
	cmd.wr_ptr_wait_success = true;
	scenario = ON_ENTRY;
	*hw = UINT32_MAX;
	sde_cmd_flip_arm(&cmd, 0);
	sde_cmd_flip_pair(&cmd, 0);
	assert(!waited && !*hw && !warnings);
	scenario = MISSING;
	sde_cmd_flip_arm(&cmd, 0);
	sde_cmd_flip_pair(&cmd, 0);
	sde_cmd_flip_pair(&cmd, 0);
	assert(!*hw && warnings == 1 && waited == 1 && cmd.flip_rd_timeouts == 1);
	assert(cmd.flip_rd_max_us == 3000 && !locks && !guard && !dev.event_lock);
	puts("PASS RD exclusions, timeout without invented edge, wrap and arrival before wait");
	return 0;
}
