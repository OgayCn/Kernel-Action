// SPDX-License-Identifier: GPL-2.0-only
/* Exercise real registration, dispatch, KMS, IRQ and QACTIVE code with two CRTCs. */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define MAX_CLIENT_NAME_LEN 32
#define SDE_FEATURE_EMULATED_ENV 0
#define UIDLE_QACTIVE_HF_OVERRIDE 0xc
#define QACTIVE (BIT(31) | BIT(0))
#define ERR_PTR(e) ((void *)(intptr_t)(e))
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define SDE_DEBUG(...) ((void)0)
#define SDE_EVT32_VERBOSE(...) ((void)0)
#define pr_err(...) ((void)0)
#define SDE_ERROR(...) (++errors)
#define wmb() ((void)0)
#define WRITE_ONCE(x, v) ((x) = (v))
#define strlcpy(dst, src, size) snprintf(dst, size, "%s", src)
#define mutex_lock(l) do { assert(!*(l)); *(l) = true; } while (0)
#define mutex_unlock(l) do { assert(*(l)); *(l) = false; } while (0)

struct link { struct link *prev, *next; };
struct sde_power_event {
	struct link list;
	u32 event_type;
	void (*cb_fnc)(u32, void *);
	void *usr;
	char client_name[MAX_CLIENT_NAME_LEN];
	bool active;
};
struct sde_power_handle {
	struct link event_list;
	u32 last_event_handled;
	bool houji_retention, phandle_lock;
	int houji_bus_error;
};
struct msm_drm_private { struct sde_power_handle phandle; };
struct drm_device { struct msm_drm_private *dev_private; void *dev; };
struct msm_kms { int irq; };
struct sde_hw_blk_reg_map { u32 reg; };
struct sde_hw_uidle {
	struct sde_hw_blk_reg_map hw;
	struct { bool active_override_enable; } ops;
	bool houji_qactive_owned;
	u32 houji_qactive_saved;
};
struct catalog { u32 features; };
struct sde_kms {
	struct msm_kms base;
	struct drm_device *dev;
	struct sde_power_event *power_event;
	struct sde_hw_uidle *hw_uidle;
	struct catalog *catalog;
	struct { int num_splash_displays; } splash_data;
	int irq_num;
	bool irq_enabled, first_kickoff, houji_bus_suspended;
};

static struct sde_power_event clients[3];
static struct msm_drm_private priv;
static struct drm_device dev = { &priv, &priv };
static struct sde_hw_uidle uidle;
static struct catalog catalog;
static struct sde_kms kms;
static bool trusted, allowed, is_houji;
static int used, depth, errors, halt_rc, release_rc, pm_drops;
static char logbuf[128];
static size_t pos;

static void record(char event)
{
	assert(pos + 1 < sizeof(logbuf));
	logbuf[pos++] = event;
	logbuf[pos] = 0;
}
static void expect(const char *want)
{
	if (strcmp(want, logbuf))
		fprintf(stderr, "expected '%s', got '%s'\n", want, logbuf);
	assert(!strcmp(want, logbuf));
	pos = 0;
	logbuf[0] = 0;
}

#define kzalloc(size, flags) (used < 3 ? &clients[used++] : NULL)
static void list_add(struct link *item, struct link *head)
{
	item->next = head->next;
	item->prev = head;
	head->next->prev = item;
	head->next = item;
}
#define walk(pos, head, dir) \
	for (struct link *p = (head)->dir; p != (head) && \
	     ((pos) = (struct sde_power_event *)p); p = p->dir)
#define list_for_each_entry(pos, head, field) walk(pos, head, next)
#define list_for_each_entry_reverse(pos, head, field) walk(pos, head, prev)
#define to_sde_kms(k) ((struct sde_kms *)(k))
#define test_bit(n, bits) ((bits) & BIT(n))
#define sde_in_trusted_vm(k) trusted
#define sde_kms_is_vbif_operation_allowed(k) allowed
static void enable_irq(int irq)
{
	assert(irq == 184 && depth == 1 && kms.power_event == &clients[0]);
	depth = 0;
	record('+');
}
static void disable_irq(int irq)
{
	assert(irq == 184 && depth == 0);
	depth = 1;
	record('-');
}
#define SDE_REG_READ(c, offset) (assert((offset) == 0xc), (c)->reg)
static void SDE_REG_WRITE(struct sde_hw_blk_reg_map *c, u32 offset, u32 val)
{
	assert(c == &uidle.hw && offset == 0xc);
	c->reg = val;
	record((val & QACTIVE) == QACTIVE ? 'Q' : 'q');
}
static int sde_vbif_houji_power(struct sde_kms *k, bool suspend)
{
	assert(k == &kms && depth == 1 && priv.phandle.phandle_lock && !trusted);
	record(suspend ? 'H' : 'R');
	return suspend ? halt_rc : release_rc;
}
#define _sde_kms_active_override(k, on) do { assert(on); record('O'); } while (0)
#define sde_vbif_axi_halt_request(k) record('V')
#define sde_kms_init_rot_sid_hw(k) record('i')
#define sde_kms_init_hw_fences(k) record('f')
#define sde_vbif_init_memtypes(k) record('m')
#define sde_kms_init_shared_hw(k) record('s')
#define _sde_kms_set_lutdma_vbif_remap(k) record('l')
#define of_machine_is_compatible(name) (is_houji && !strcmp(name, "xiaomi,houji"))
#define SDE_POWER_HANDLE_DBUS_ID_MAX 3
#define sde_power_data_bus_set_quota(...) ((void)0)
#define _sde_debugfs_init(k) 0
#define drm_for_each_crtc(c, dev) for ((c) = NULL; (c); (c) = NULL)
#define sde_crtc_post_init(dev, c) assert((dev) && (c))
static void pm_runtime_put_sync(void *device)
{
	assert(device == dev.dev && (kms.power_event || depth == 1));
	pm_drops++;
}

#include "power.inc"

#define DOWN SDE_POWER_EVENT_PRE_DISABLE
#define UP SDE_POWER_EVENT_POST_ENABLE
#define OFF SDE_POWER_EVENT_POST_DISABLE
#define MMRM SDE_POWER_EVENT_MMRM_CALLBACK

static void crtc(u32 type, void *usr)
{
	assert(priv.phandle.phandle_lock);
	const char *ids = usr;
	record(ids[type == DOWN ? 0 : type == UP ? 1 : type == OFF ? 2 : 3]);
}

static void fire(u32 type, int rc, const char *order)
{
	struct sde_power_handle *h = &priv.phandle;
	mutex_lock(&h->phandle_lock);
	int result = sde_power_event_trigger_locked(h, type);
	assert(result == rc && h->last_event_handled == type);
	mutex_unlock(&h->phandle_lock);
	expect(order);
	if (type == DOWN || type == UP) {
		assert(depth == (type == DOWN));
		assert(kms.irq_enabled == (type == UP) && kms.first_kickoff == (type == UP));
	}
}

static void setup(bool houji)
{
	struct sde_power_handle *h = &priv.phandle;
	*h = (struct sde_power_handle){0};
	h->event_list.prev = h->event_list.next = &h->event_list;
	kms = (struct sde_kms){ .base.irq = 184, .irq_num = 184, .dev = &dev,
		.hw_uidle = &uidle, .catalog = &catalog };
	uidle = (struct sde_hw_uidle){ .ops.active_override_enable = true, .hw.reg = BIT(9) };
	catalog.features = 0;
	trusted = false;
	allowed = true;
	is_houji = houji;
	pm_drops = errors = halt_rc = release_rc = 0;
	depth = 1;
	memset(clients, 0, sizeof(clients));
	/* Fail allocation before the first POST_ENABLE. IRQ_NOAUTOEN must hold. */
	used = 3;
	assert(sde_kms_postinit(&kms.base) == -ENOMEM);
	assert(!kms.power_event && depth == 1 && pm_drops == 1);
	expect("");
	used = pm_drops = 0;
	assert(!sde_kms_postinit(&kms.base));
	assert(h->houji_retention == houji && pm_drops == 1);
	expect("+ifmsl");
	assert(depth == 0 && kms.first_kickoff && !kms.houji_bus_suspended);
	assert(sde_power_handle_register_event(h, DOWN | UP | OFF | MMRM, crtc,
					       "aA1x", "crtc1") == &clients[1]);
	assert(sde_power_handle_register_event(h, DOWN | UP | OFF | MMRM, crtc,
					       "bB2y", "crtc2") == &clients[2]);
	assert(sde_power_handle_register_event(h, UP, crtc, NULL, "fail") == ERR_PTR(-ENOMEM));
	fire(SDE_POWER_EVENT_PRE_ENABLE, -EPERM, "");
	fire(MMRM, 0, "yx");
}

static void retained(void)
{
	setup(true);
	for (int i = 0; i < 4; i++) {
		uidle.hw.reg = BIT(9) | (i & 1);
		fire(DOWN, 0, "ba-QH");
		assert(kms.houji_bus_suspended && uidle.houji_qactive_owned);
		assert(uidle.hw.reg == (BIT(9) | QACTIVE));
		fire(OFF, 0, "21");
		uidle.hw.reg |= BIT(7);
		fire(UP, 0, "Rq+ifmslAB");
		assert(!kms.houji_bus_suspended && !uidle.houji_qactive_owned);
		assert(uidle.hw.reg == (BIT(9) | BIT(7) | (i & 1)));
	}
	assert(!errors);
	/* External override, or a register reset during a full collapse. */
	uidle.hw.reg = BIT(31) | BIT(6);
	fire(DOWN, 0, "ba-H");
	fire(UP, 0, "R+ifmslAB");
	assert(uidle.hw.reg == (BIT(31) | BIT(6)) && !uidle.houji_qactive_owned);
	uidle.hw.reg = BIT(0);
	fire(DOWN, 0, "ba-QH");
	uidle.hw.reg = 0;
	fire(UP, 0, "R+ifmslAB");
	assert(!uidle.hw.reg && !uidle.houji_qactive_owned);
}

static void failures(void)
{
	setup(true);
	halt_rc = -ETIMEDOUT;
	fire(DOWN, 0, "ba-QH");
	assert(errors == 1 && kms.houji_bus_suspended);
	release_rc = -ETIMEDOUT;
	fire(UP, 0, "R+ifmslAB");
	assert(errors == 2 && kms.houji_bus_suspended && uidle.houji_qactive_owned);
	assert(priv.phandle.houji_bus_error == -ETIMEDOUT);
	assert((uidle.hw.reg & QACTIVE) == QACTIVE);
	halt_rc = release_rc = 0;
	fire(DOWN, 0, "ba-QH");
	fire(UP, 0, "Rq+ifmslAB");
	assert(errors == 2 && !kms.houji_bus_suspended && !uidle.houji_qactive_owned);
	assert(!priv.phandle.houji_bus_error);
	assert(uidle.hw.reg == BIT(9));
}

static void variants(void)
{
	setup(true);
	trusted = true;
	fire(DOWN, 0, "ba-");
	fire(UP, 0, "+ifAB");
	trusted = false;
	allowed = false;
	fire(DOWN, 0, "ba-");
	fire(UP, 0, "+ifmslAB");
	allowed = true;
	catalog.features = BIT(SDE_FEATURE_EMULATED_ENV);
	fire(DOWN, 0, "ba-");
	fire(UP, 0, "+ifmslAB");
	catalog.features = 0;
	uidle.ops.active_override_enable = false;
	fire(DOWN, 0, "ba-H");
	fire(UP, 0, "R+ifmslAB");
	kms.hw_uidle = NULL;
	kms.splash_data.num_splash_displays = 1;
	fire(DOWN, 0, "ba-H");
	fire(UP, 0, "R+ifAB");
	assert(!errors && !uidle.houji_qactive_owned);

	setup(false);
	fire(DOWN, 0, "ba-OV");
	fire(OFF, 0, "21");
	fire(UP, 0, "BA+ifmsl");
	assert(!errors && !kms.houji_bus_suspended && uidle.hw.reg == BIT(9));
}

int main(void)
{
	sde_kms_handle_power_event(UP, NULL);
	retained();
	failures();
	variants();
	puts("PASS: SDE power callback order, IRQ depth, QACTIVE, failed resume and legacy path");
	return 0;
}
