// SPDX-License-Identifier: GPL-2.0-only
/* Host model of one CRTC and its power listener, with lock-order checks. */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint32_t u32;
#define LINUX_VERSION_CODE 703
#define KERNEL_VERSION(a,b,c) (100 * (a) + (b))
#define MAX_CLIENT_NAME_LEN 32
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define IS_ERR_OR_NULL(p) (!(p) || IS_ERR(p))
#define PTR_ERR(p) ((long)(intptr_t)(p))
#define xchg(p, v) __atomic_exchange_n(p, v, __ATOMIC_SEQ_CST)
#define strlcpy(dst, src, n) snprintf(dst, n, "%s", src)

struct sde_power_event {
	int list;
	u32 event_type;
	void (*cb_fnc)(u32, void *);
	void *usr;
	char client_name[MAX_CLIENT_NAME_LEN];
	bool active;
};
struct sde_power_handle { bool phandle_lock; int event_list; };
struct msm_drm_private { struct sde_power_handle phandle; };
struct drm_minor { void *kdev; };
struct drm_device { struct msm_drm_private *dev_private; struct drm_minor *primary; };
struct drm_crtc_state { bool active, enable; int encoder_mask; };
struct drm_atomic_state;
struct sde_opr_value { int value; };
struct drm_crtc { struct drm_device *dev; struct drm_crtc_state *state; };
struct sde_crtc_state {
	struct drm_crtc_state base;
	struct { bool panel_line_insertion_enable; } line_insertion;
	int num_connectors;
	void *rsc_client;
	bool rsc_update;
};
struct sde_crtc {
	struct drm_crtc base;
	struct sde_power_event *power_event;
	bool enabled, crtc_lock, spin_lock, opr_event_notify_enabled;
	int cached_encoder_mask, previous_opr_value, frame_pending;
	void *vsync_event_sf, *retire_frame_event_sf, *sysfs_dev, *blob_info;
	int vblank_cb_time, vblank_cb_count, vblank_last_cb_time;
	char name[MAX_CLIENT_NAME_LEN];
};
struct sde_crtc_irq_info {
	int (*func)(struct drm_crtc *, bool, int *);
	int irq;
};
struct sde_kms { int *catalog; };
struct msm_display_mode { int dummy; };
enum sde_intf_mode { INTF_MODE_WB_BLOCK, INTF_MODE_WB_LINE, PANEL };

static struct msm_drm_private priv;
static struct drm_minor minor = { .kdev = &priv };
static struct drm_device dev = { &priv, &minor };
static struct sde_crtc_state state;
static struct sde_crtc obj;
static struct sde_power_event listener;
static struct msm_display_mode mode;
static int catalog;
static struct sde_kms hw = { &catalog };
static bool powered, valid_mode, fail_alloc, linked, freed;
static int errors, released, callbacks;
#define SDE_ERROR(...) (++errors)
#define pr_err(...) (++errors)
#define SDE_EVT32(...) ((void)0)
#define SDE_EVT32_VERBOSE(...) ((void)0)
#define SDE_DEBUG(...) ((void)0)
#define WARN(...) assert(0)
#define kzalloc(size, flags) (fail_alloc ? NULL : &listener)

static void mutex_lock(bool *lock)
{
	assert(!*lock && (!freed || lock == &priv.phandle.phandle_lock));
	/* A power callback may enter the CRTC but never the reverse. */
	if (lock == &priv.phandle.phandle_lock)
		assert(!obj.crtc_lock);
	*lock = true;
}
static void mutex_unlock(bool *lock)
{
	assert(*lock);
	*lock = false;
}
static void list_add(int *item, int *head)
{
	assert(priv.phandle.phandle_lock && !linked && item == &listener.list);
	linked = true;
}
static void list_del_init(int *item)
{
	assert(priv.phandle.phandle_lock && linked && item == &listener.list);
	linked = false;
}
static void detached(void)
{
	assert(!linked && !obj.power_event && !freed);
}
static void kfree(void *p)
{
	detached();
	if (p == &listener)
		released++;
	else {
		assert(p == &obj && !obj.crtc_lock);
		freed = true;
	}
}

#define to_sde_crtc(c) ((struct sde_crtc *)(c))
#define to_sde_crtc_state(s) ((struct sde_crtc_state *)(s))
#define _sde_crtc_get_kms(c) (&hw)
#define sde_kms_power_resource_is_enabled(d) powered
#define sde_crtc_get_msm_mode(s) (valid_mode ? &mode : NULL)
#define sde_crtc_get_intf_mode(...) PANEL
#define msm_is_mode_seamless_dms(m) false
#define msm_is_mode_seamless_dyn_clk(m) false
#define test_bit(...) false
#define atomic_read(p) (*(p))
#define atomic_set(p, n) (*(p) = (n))
#define spin_lock_irqsave(p, flags) do { (flags) = 0; mutex_lock(p); } while (0)
#define spin_unlock_irqrestore(p, flags) do { assert(!(flags)); mutex_unlock(p); } while (0)
#define drm_for_each_encoder_mask(e, ...) for ((e) = NULL; (e); (e) = NULL)
#define list_for_each_entry(n, ...) for ((n) = NULL; (n); (n) = NULL)
#define sde_encoder_in_cont_splash(e) false
#define sde_crtc_is_line_insertion_supported(c) false
#define sde_crtc_mmrm_cb_notification(c) (++callbacks)
#define sde_crtc_event_notify(c,t,p,n) ((void)(p))
#define sde_cp_crtc_suspend(c) assert(obj.crtc_lock)
#define sde_fence_signal(f, t, r, ctl) do { (void)(ctl); detached(); } while (0)
#define _sde_crtc_get_hw_ctl(c) NULL
#define kthread_flush_worker(w) do { assert(priv && !obj.crtc_lock); } while (0)
#define sysfs_put(p) detached()
static int sysfs_fault, events, vblanks, unregistered;
typedef int ktime_t;
#define ktime_set(a, b) (a)
#define ktime_compare(a, b) ((a) - (b))
#define DRM_DEBUG_VBL(...) ((void)0)
#define device_create_with_groups(...) (sysfs_fault == 1 ? ERR_PTR(-ENOMEM) : (void *)&minor)
#define device_unregister(p) do { assert(!IS_ERR_OR_NULL(p)); detached(); ++unregistered; } while (0)
#define sysfs_get_dirent(node, name) (sysfs_fault == 2 && !strcmp(name, "vsync_event") ? NULL : &dev)
#define sysfs_notify_dirent(p) do { assert(p); ++events; } while (0)
#define drm_crtc_handle_vblank(c) (++vblanks)
#define drm_property_blob_put(p) detached()
#define msm_property_destroy(p) detached()
#define sde_cp_crtc_destroy_properties(c) detached()
#define sde_fence_deinit(f) detached()
#define _sde_crtc_deinit_events(c) detached()
#define sde_crtc_clear_frame_data(c) detached()
#define drm_crtc_cleanup(c) detached()
#define mutex_destroy(l) assert(!*(l))
#define sde_crtc_post_ipc(...) ((void)0)
#define sde_encoder_idle_pc_enter(...) ((void)0)
#define sde_cp_crtc_pre_ipc(...) ((void)0)
#define sde_crtc_reset_sw_state(...) ((void)0)
#define _sde_crtc_flush_vblank_events(...) ((void)0)
#define drm_crtc_vblank_off(...) ((void)0)
#define kthread_cancel_delayed_work_sync(...) ((void)0)
#define sde_core_perf_crtc_update_uidle(...) ((void)0)
#define sde_core_perf_crtc_release_bw(...) ((void)0)
#define sde_core_perf_crtc_update(...) ((void)0)
#define sde_encoder_register_frame_event_callback(...) ((void)0)
#define sde_encoder_control_idle_pc(...) ((void)0)
#define sde_connector_commit_reset(...) ((void)0)
#define _sde_crtc_reset(...) ((void)0)
#define sde_cp_crtc_disable(...) ((void)0)
#define drm_crtc_set_max_vblank_count(...) ((void)0)
#define drm_crtc_vblank_on(...) ((void)0)
#define sde_crtc_static_img_control(...) ((void)0)
#define sde_cp_crtc_enable(...) ((void)0)
#define sde_cp_crtc_resume(...) ((void)0)
#define sde_connector_schedule_status_work(...) ((void)0)
#define _sde_crtc_reserve_resource(...) ((void)0)

#include "crtc.inc"

static void setup(void)
{
	obj = (struct sde_crtc){ .base = { &dev, &state.base }, .sysfs_dev = &dev };
	errors = released = callbacks = 0;
	valid_mode = powered = true;
	fail_alloc = freed = false;
	detached();
}
static void notify(void)
{
	mutex_lock(&priv.phandle.phandle_lock);
	if (linked)
		listener.cb_fnc(SDE_POWER_EVENT_MMRM_CALLBACK, listener.usr);
	mutex_unlock(&priv.phandle.phandle_lock);
}
static void destroy(int count)
{
	int before = callbacks;
	sde_crtc_destroy(&obj.base);
	assert(freed && !linked && released == count && !priv.phandle.phandle_lock);
	/* A later runtime PM notification must never see the freed object. */
	notify();
	assert(!linked && callbacks == before);
}

int main(void)
{
	for (sysfs_fault = 0; sysfs_fault <= 2; ++sysfs_fault) {
		setup();
		obj.sysfs_dev = NULL;
		events = vblanks = unregistered = 0;
		assert(sde_crtc_post_init(&dev, &obj.base) == (sysfs_fault == 1 ? -ENOMEM : 0));
		assert(!!obj.sysfs_dev == (sysfs_fault != 1));
		sde_crtc_vblank_notify(&obj.base, 1);
		sde_crtc_vblank_notify(&obj.base, 2);
		assert(vblanks == 2 && events == (sysfs_fault ? 0 : 2));
		destroy(0);
		assert(unregistered == (sysfs_fault != 1));
	}
	setup();
	valid_mode = false;
	sde_crtc_enable(&obj.base, NULL);
	assert(errors == 1 && !obj.crtc_lock && !linked);
	valid_mode = true;
	sde_crtc_enable(&obj.base, NULL);
	notify();
	assert(callbacks == 1 && linked);
	sde_crtc_disable(&obj.base);
	notify();
	assert(!linked && released == 1 && callbacks == 1);
	sde_crtc_disable(&obj.base);
	destroy(1);

	setup();
	sde_crtc_enable(&obj.base, NULL);
	sde_crtc_disable(&obj.base);
	sde_crtc_enable(&obj.base, NULL);
	notify();
	assert(callbacks == 1);
	destroy(2);

	setup();
	sde_crtc_enable(&obj.base, NULL);
	powered = false;
	sde_crtc_disable(&obj.base);
	assert(errors == 1 && linked);
	destroy(1);

	setup();
	fail_alloc = true;
	sde_crtc_enable(&obj.base, NULL);
	assert(!obj.power_event && errors == 1);
	destroy(0);
	puts("PASS: CRTC invalid mode, disable, repeated detach, failed shutdown and registration");
	return 0;
}
