// SPDX-License-Identifier: GPL-2.0-only
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define EPROBE_DEFER 517
#ifndef EOPNOTSUPP
#define EOPNOTSUPP 95
#endif
#define BIT(n) (1U << (n))
#define HOUJI_IRQ_VOTE BIT(1)
#define WRITE_ONCE(x, y) ((x) = (y))
typedef uint32_t u32;
typedef uint8_t u8;
struct device_node {
	const char *name;
	unsigned int pin;
	bool active;
};
struct device { struct device_node *of_node; };
struct platform_device { struct device dev; };
struct platform_pwr_data {
	struct platform_device *pdev;
	int sw_cntrl_gpio, bt_gpio_sw_ctrl;
	bool bt_sec_hw_disable, sec_peri_feature_disable, is_multi_tech_soc_dt, houji_wake_owned;
};
struct of_phandle_args {
	struct device_node *np;
	int args_count;
	u32 args[2];
};
struct msm_pingroup { int intr_wakeup_present_bit, intr_wakeup_enable_bit; };
struct soc {
	unsigned int ngroups, ngpios;
	struct msm_pingroup groups[20];
};
struct msm_pinctrl {
	struct device *dev;
	struct soc *soc;
	u8 radio_votes[2];
	int chip, lock;
};
static struct device_node provider, foreign;
static struct device tlmm = { &provider };
static struct soc info = { .ngroups = 20, .ngpios = 20, .groups = { [18] = {6,7}, [19] = {6,7} } };
static struct msm_pinctrl ctrl = { .dev = &tlmm, .soc = &info };
static struct msm_pinctrl *houji_swr_ctrl = &ctrl;
static int refs, scans, writes, fault, houji_swr_lock;
static u32 cfg[2] = { 0xabcdef40, 0x98765440 };
#define gpio_is_valid(n) ((n) >= 0)
#define of_device_is_available(n) ((n)->active)
#define of_device_is_compatible(n, s) (!strcmp((n)->name, (s)))
#define gpiochip_line_is_valid(c, n) (fault != 7)
#define mutex_lock(m) assert(++*(m) == 1)
#define mutex_unlock(m) assert(--*(m) == 0)
#define raw_spin_lock_irqsave(m, f) do { (f) = 1; mutex_lock(m); } while (0)
#define raw_spin_unlock_irqrestore(m, f) do { assert(f); mutex_unlock(m); } while (0)
#define of_node_put(n) assert(--refs == 0)
static int of_property_count_u32_elems(struct device_node *np, const char *key)
{
	if (!strcmp(key, "mpm_wake_set_gpios"))
		return fault == 1 ? -1 : np->pin == 18 ? 1 : 2;
	return fault == 2 ? 2 : 3;
}
static int of_property_read_u32_array(struct device_node *np, const char *key, u32 *ids, int n)
{
	assert(n == of_property_count_u32_elems(np, key));
	ids[0] = fault == 3 ? 17 : 18;
	if (n == 2)
		ids[1] = 19;
	return fault == 8;
}
static int of_parse_phandle_with_args(struct device_node *np, const char *key, const char *cells,
				      int i, struct of_phandle_args *spec)
{
	assert(!i && !strcmp(cells, "#gpio-cells"));
	if (fault == 4)
		return -1;
	refs++;
	spec->np = fault == 5 ? &foreign : &provider;
	spec->args_count = fault == 9 ? 1 : 2;
	if (np->pin == 18)
		assert(!strcmp(key, "qcom,bt-sw-ctrl-gpio"));
	else
		assert(!strcmp(key, "qcom,sw-ctrl-gpio") || !strcmp(key, "qcom,wlan-sw-ctrl-gpio"));
	spec->args[0] = fault == 10 ? 17 : !strcmp(key, "qcom,wlan-sw-ctrl-gpio") ? 19 : 18;
	spec->args[1] = fault == 6;
	return 0;
}
static u32 msm_readl_intr_cfg(struct msm_pinctrl *p, const struct msm_pingroup *g)
{
	assert(p->lock && houji_swr_lock);
	scans++;
	return cfg[g - &info.groups[18]];
}
static void msm_writel_intr_cfg(u32 value, struct msm_pinctrl *p, const struct msm_pingroup *g)
{
	assert(p->lock && houji_swr_lock);
	writes++;
	if (fault != 11)
		cfg[g - &info.groups[18]] = value;
}

/* functions */

int main(void)
{
	struct device_node bt = {"qcom,kiwi", 18, true}, wifi = {"qcom,cnss-kiwi", 19, true};
	struct platform_device client = {{&bt}};
	struct device wlan = {&wifi};
	struct platform_pwr_data p = {.pdev=&client, .sw_cntrl_gpio=18, .bt_gpio_sw_ctrl=518};
	const u8 users[] = {HOUJI_BT_VOTE, HOUJI_WIFI_VOTE, HOUJI_IRQ_VOTE};

	for (unsigned int pin = 0; pin < 300; pin++) {
		assert((houji_radio_line(true, pin, 1, 18, 0) > 0) == (pin == 18));
		assert((houji_radio_line(false, pin, 2, 18, 19) > 0) == (pin == 18 || pin == 19));
		assert(houji_radio_line(false, pin, 2, 19, 18) < 0);
	}
	for (unsigned int seed = 0; seed < 2; seed++) {
		for (unsigned int n = 0; n < 46656; n++) {
			u32 reg = 0xc0350040 | (seed << 7);
			u8 votes = 0;
			bool enabled[3] = {};
			unsigned int seq = n;

			for (unsigned int i = 0; i < 6; i++, seq /= 6) {
				unsigned int who = (seq % 6) / 2;
				enabled[who] = seq & 1;
				reg = houji_radio_vote(&votes, users[who], enabled[who], reg, BIT(7));
				assert((reg & ~BIT(7)) == 0xc0350040);
				assert(!!(reg & BIT(7)) == (seed || enabled[0] || enabled[1] || enabled[2]));
			}
		}
	}
	assert(houji_bt_wake(&p, -EIO) == -EIO && houji_bt_wake(&p, 1) == -EIO);
	p.bt_sec_hw_disable = true;
	assert(houji_bt_wake(&p, 0) == -EACCES);
	p.bt_sec_hw_disable = false;
	p.sec_peri_feature_disable = true;
	assert(houji_bt_wake(&p, 0) == -EACCES);
	p.sec_peri_feature_disable = false;
	houji_swr_ctrl = NULL;
	assert(houji_bt_wake(&p, 0) == -EPROBE_DEFER);
	houji_swr_ctrl = &ctrl;
	for (fault = 1; fault <= 10; fault++)
		assert(houji_bt_wake(&p, 0) < 0 && !refs && !ctrl.lock && !houji_swr_lock);
	assert(!scans && !writes && !p.houji_wake_owned);
	assert(houji_bt_wake(&p, 0) == -EIO && !ctrl.radio_votes[0] && !p.houji_wake_owned);
	fault = 0;
	cfg[0] &= ~BIT(6);
	assert(houji_bt_wake(&p, 0) == -EOPNOTSUPP && writes == 1);
	cfg[0] |= BIT(6);
	assert(!houji_bt_wake(&p, 0) && p.houji_wake_owned);
	assert(!houji_bt_wake(&p, 0));
	assert(!houji_radio_set_wake(&wlan, 18, true));
	assert(!houji_radio_set_wake(&wlan, 19, true));
	assert(!houji_radio_set_wake(&client.dev, 18, false));
	assert(cfg[0] == 0xabcdefc0 && cfg[1] == 0x987654c0);
	assert(!houji_radio_set_wake(&wlan, 18, false));
	assert(cfg[0] == 0xabcdef40 && cfg[1] == 0x987654c0);
	assert(!houji_radio_set_wake(&wlan, 19, false));
	assert(cfg[1] == 0x98765440 && !refs && !ctrl.lock && !houji_swr_lock);
	puts("PASS 93312 shared wake sequences, 300 pins, two simulated SW_CTRL lines and error paths");
	return 0;
}
