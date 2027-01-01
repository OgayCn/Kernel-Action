// SPDX-License-Identifier: GPL-2.0-only
/* Host harness. Track ownership only, never drive a codec. */
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
typedef uint32_t u32;
#define CONFIG_TARGET_PRODUCT_HOUJI 1
#define IS_ENABLED(x) 0
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

enum {
	POWER = 1, RAMP = 2, IRQ = 4, DSP = 8, HB = 16, COMPONENT = 32, ATTR = 64,
	CS35L41_IRQ1_STATUS4, CS35L41_IRQ1_STATUS3, CS35L41_DEVID, CS35L41_REVID,
	CS35L41_OTP_BOOT_DONE = 1, CS35L41_OTP_BOOT_ERR = 2,
	CS35L41_CHIP_ID = 5, CS35L41R_CHIP_ID = 6, CS35L41_MTLREVID_MASK = 1,
	CS35L41_REVID_A0 = 10, CS35L41_REVID_B0 = 12, CS35L41_REVID_B2 = 14,
	CS35L41_OUTPUT_DEV_SPK, CS35L41_HIBERNATE_INCOMPATIBLE,
	CS35L41_HIBERNATE_NOT_LOADED, CS35L41_TRIM_CACHE_REGIONS = 2
};
struct cs35l41_platform_data { int fwname_use_revid, hibernate_enable; };
struct test_dev { int of_node; };
struct cs35l41_private {
	struct test_dev *dev;
	struct cs35l41_platform_data pdata;
	struct { int supply; } supplies[2];
	struct { char *part; } dsp;
	struct {
		int vol_mutex, dig_vol, ramp_init_att, ramp_knee_att, ramp_knee_time;
		int ramp_end_time, auto_ramp_timeout, output_dev, prev_active_dev, ramp_wq;
	} vol_ctl;
	struct {
		int extclk_cfg, asp_wl, asp_width, asp_fmt, sclk_fmt, clock_mode, lrclk_fmt, fs_cfg;
	} reset_cache;
	int fast_switch_en, fast_switch_file_idx, fast_switch_need_dapm_apply;
	int reload_tuning, num_supplies, reset_gpio, addr, amp_hibernate;
	int force_int_lock, hb_lock, rate_lock, wq;
	u32 trim_cache[2];
	char *dt_name;
	int *dai_driver;
};
static const int cs35l41_supplies[2] = {1, 2}, cs35l41_dai[1] = {1};
static const struct { int size; } cs35l41_trim_cache_regs[2] = {{1}, {1}};
static int resources, locks, call, inject, rev, scenario, dai[1], drained;

static int operation(void) { return ++call == inject ? -EIO : 0; }
static int acquire(int bit)
{
	assert(!(resources & bit));
	if (operation())
		return -EIO;
	resources |= bit;
	return 0;
}
static void release(int bit)
{
	assert(resources & bit);
	if (bit == POWER)
		assert(resources == POWER && !locks);
	if (bit == RAMP || bit == HB)
		assert((drained & bit) && !(resources & COMPONENT));
	if (bit == COMPONENT)
		assert((resources & (DSP | RAMP | HB | POWER | IRQ | ATTR)) ==
		       (DSP | RAMP | HB | POWER | IRQ));
	if (bit == DSP)
		assert(!(resources & (COMPONENT | HB)));
	resources &= ~bit;
}
static void mutex_init(int *lock) { assert(!*lock); *lock = 1; locks++; }
static void mutex_destroy(int *lock) { assert(*lock); *lock = 0; locks--; }
static int read_reg(int reg, u32 *value)
{
	assert(resources & POWER);
	if (operation())
		return -EIO;
	switch (reg) {
	case CS35L41_IRQ1_STATUS4: *value = scenario == 1 ? 0 : CS35L41_OTP_BOOT_DONE; break;
	case CS35L41_IRQ1_STATUS3: *value = scenario == 2 ? CS35L41_OTP_BOOT_ERR : 0; break;
	case CS35L41_DEVID: *value = scenario == 3 ? 0 : CS35L41_CHIP_ID; break;
	case CS35L41_REVID: *value = rev; break;
	default: assert(0);
	}
	return 0;
}
static int dsp_start(struct cs35l41_private *p)
{
	if (acquire(DSP))
		return -EIO;
	mutex_init(&p->rate_lock);
	return 0;
}
static int queue_new(const char *name)
{
	int bit = strcmp(name, "cs35l41_ramp") ? HB : RAMP;
	return acquire(bit) ? 0 : bit;
}
static int register_amp(struct cs35l41_private *p)
{
	assert(p->hb_lock && p->rate_lock && p->force_int_lock && p->vol_ctl.vol_mutex);
	assert(resources == (POWER | IRQ | RAMP | DSP | HB));
	return acquire(COMPONENT);
}

#define dev_err(...) ((void)0)
#define dev_info(...) ((void)0)
#define devm_regulator_bulk_get(...) operation()
#define regulator_bulk_enable(...) acquire(POWER)
#define regulator_bulk_disable(...) release(POWER)
#define cs35l41_handle_of_data(...) operation()
#define devm_gpiod_get(...) operation()
#define IS_ERR(x) ((x) < 0)
#define PTR_ERR(x) (x)
#define gpiod_set_value_cansleep(...) ((void)0)
#define usleep_range(...) ((void)0)
#define cs35l41_spksw_gpio_init(...) operation()
#define cs35l41_rcv_handset_switch_init(...) operation()
#define regmap_read(map, reg, dest) read_reg(reg, dest)
#define regmap_raw_read(map, reg, dst, size) ((void)(*(dst) = 0), operation())
#define regmap_write(...) operation()
#define regmap_multi_reg_write(...) operation()
#define regmap_update_bits(...) operation()
#define cs35l41_irq_gpio_config(...) 0
#define atomic_set(...) ((void)0)
#define create_singlethread_workqueue(name) queue_new(name)
#define INIT_WORK(...) ((void)0)
#define INIT_DELAYED_WORK(...) ((void)0)
#define devm_request_threaded_irq(...) ((void)irq_pol, acquire(IRQ))
#define devm_free_irq(...) release(IRQ)
#define cs35l41_otp_unpack(...) operation()
#define cs35l41_dsp_init(p) dsp_start(p)
#define devm_kzalloc(...) (operation() ? NULL : dai)
#define cs35lxx_dai_drv_append_suffix(...) operation()
#define cs35l41_preset_sample_rate(...) operation()
#define snd_soc_register_component(...) register_amp(cs35l41)
#define snd_soc_unregister_component(...) release(COMPONENT)
#define sysfs_create_group(...) acquire(ATTR)
#define sysfs_remove_group(...) release(ATTR)
#define cancel_work_sync(...) ((void)(drained |= RAMP))
#define cancel_delayed_work_sync(...) ((void)(drained |= HB))
#define destroy_workqueue(id) release(id)
#define wm_adsp2_remove(...) release(DSP)

/* DRIVER */

static int cycle(int suffix, int fail, int special)
{
	struct cs35l41_private p = {0};
	int result;

	call = drained = 0;
	inject = fail;
	scenario = special;
	p.dev = &(struct test_dev){1};
	p.addr = suffix;
	result = cs35l41_probe(&p, NULL);
	if (fail || special) {
		assert(result < 0);
	} else {
		assert(result == 0 && resources == 127);
		assert(cs35l41_remove(&p) == 0);
	}
	assert(!resources && !locks);
	return call;
}

int main(void)
{
	int faults = 0, wires = 0;
	for (int i = 0; i < 128; i++)
		for (int j = 0; j < 128; j++)
			for (int flags = 0; flags < 8; flags++) {
				bool valid = (i == 64 && j == 40 && flags == 1) ||
					     (i == 66 && j == 42 && flags == 6);
				assert((houji_amp_check(i, j, flags & 1, flags & 2, flags & 4) == 0) == valid);
				wires++;
			}
	for (rev = CS35L41_REVID_A0; rev <= CS35L41_REVID_B2; rev += 2) {
		for (int addr = 40; addr <= 42; addr += 2) {
			int n = cycle(addr, 0, 0) - 1; /* final mask write during remove */
			for (int fail = 1; fail <= n; fail++) {
				cycle(addr, fail, 0);
				faults++;
			}
			for (int mode = 1; mode <= 3; mode++) {
				cycle(addr, 0, mode);
				faults++;
			}
			cycle(addr, 0, 0);
		}
	}
	printf("PASS %d wiring inputs, %d probe failures and 12 full lifecycles\n", wires, faults);
	return 0;
}
