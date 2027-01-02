// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define __must_check
#define pr_err(...) ((void)0)
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
typedef uint32_t u32;
struct clk { int id, prepared, enabled; };
struct clk_bulk_data { const char *id; struct clk *clk; };
struct device { bool of_node; void *data; };
struct lpi_pinctrl {
	struct device *dev;
	struct clk_bulk_data votes[2];
	bool houji_clocks, votes_held;
};
static struct clk hw[2];
static bool houji, duplicate, active;
static int fault, reads, usage, init_error, other;
static void (*cleanup)(void *);

#define of_device_is_compatible(node, name) ((node) && !strcmp(name, "qcom,sm8650-lpass-lpi-pinctrl"))
#define of_machine_is_compatible(name) (houji && !strcmp(name, "xiaomi,houji"))
#define dev_err_probe(dev, ret, msg) (ret)
#define dev_get_drvdata(dev) ((dev)->data)
#define clk_is_match(a, b) ((a) == (b))
#define devm_pm_clk_create(dev) (other++, 0)
#define of_pm_clk_add_clks(dev) (other++, 2)
#define pm_clk_resume(dev) (other++, 0)
#define pm_clk_suspend(dev) (other++, 0)
static int devm_clk_bulk_get(struct device *d, int n, struct clk_bulk_data *v)
{
	assert(d && n == 2 && !strcmp(v[0].id, "core") && !strcmp(v[1].id, "audio"));
	v[0].clk = hw;
	v[1].clk = hw + !duplicate;
	return init_error;
}
static int devm_add_action_or_reset(struct device *d, void (*action)(void *), void *data)
{
	assert(data == d->data);
	cleanup = action;
	return 0;
}
static int clk_prepare(struct clk *c)
{
	if (fault == c->id + 1)
		return -ETIMEDOUT;
	c->prepared++;
	return 0;
}
static int clk_enable(struct clk *c)
{
	assert(c->prepared > c->enabled);
	if (fault == c->id + 3)
		return -EIO;
	c->enabled++;
	return 0;
}
static void clk_disable(struct clk *c) { assert(c->enabled > 0); c->enabled--; }
static void clk_unprepare(struct clk *c) { assert(c->prepared > c->enabled); c->prepared--; }
static int sm8650_lpi_resume(struct device *);
static int pm_runtime_resume_and_get(struct device *dev)
{
	int ret = active ? 0 : sm8650_lpi_resume(dev);
	if (!ret) {
		active = true;
		usage++;
	}
	return ret;
}
static int pm_runtime_put_autosuspend(struct device *dev)
{
	assert(dev && usage > 0);
	usage--;
	return 0;
}
static void lpi_gpio_read_reg(struct lpi_pinctrl *p, unsigned int pin, unsigned int addr, u32 *v)
{
	assert(p->votes_held && active && usage && pin == 4 && addr == 0);
	reads++;
	*v = 0x15;
}

/* tested */

static void votes(int held, int shared)
{
	for (int i = 0; i < 2; i++) {
		int expected = held + ((shared >> i) & 1);
		assert(hw[i].prepared == expected && hw[i].enabled == expected);
	}
}

int main(void)
{
	struct device dev = {0};
	struct lpi_pinctrl p = { .dev = &dev };
	dev.data = &p;
	for (int mask = 0; mask < 3; mask++) {
		dev.of_node = mask & 1;
		houji = mask & 2;
		assert(!lpi_setup_clocks(&p) && !p.houji_clocks);
		assert(!sm8650_lpi_resume(&dev) && !sm8650_lpi_suspend(&dev));
	}
	assert(other == 12 && !cleanup);
	houji = dev.of_node = true;
	init_error = -517;
	assert(lpi_setup_clocks(&p) == -517 && !cleanup);
	init_error = 0;
	duplicate = true;
	assert(lpi_setup_clocks(&p) == -EINVAL && !cleanup);
	duplicate = false;
	assert(!lpi_setup_clocks(&p) && cleanup && p.houji_clocks);
	int cases = 0;
	for (int shared = 0; shared < 4; shared++)
	for (int failure = 0; failure <= 4; failure++)
	for (int close_active = 0; close_active <= 1; close_active++)
	for (int repeat = 1; repeat <= 16; repeat++) {
		for (int i = 0; i < 2; i++) {
			int ref = (shared >> i) & 1;
			hw[i] = (struct clk){ i, ref, ref };
		}
		u32 value = 0;
		reads = 0;
		active = true;
		assert(lpi_gpio_read(&p, 4, 0, &value) == -EIO);
		assert(!reads && !usage && !value);
		active = false;
		fault = failure;
		if (fault) {
			assert(lpi_gpio_read(&p, 4, 0, &value) == (fault < 3 ? -ETIMEDOUT : -EIO));
			assert(!reads && !active && !p.votes_held && !usage && !value);
			votes(0, shared);
		}
		fault = 0;
		for (int i = 0; i < repeat; i++) {
			assert(!lpi_gpio_read(&p, 4, 0, &value) && value == 0x15);
			assert(!sm8650_lpi_resume(&dev) && p.votes_held && !usage);
			votes(1, shared);
		}
		assert(reads == repeat);
		if (!close_active)
			assert(!sm8650_lpi_suspend(&dev));
		cleanup(&p);
		assert(!p.votes_held);
		votes(0, shared);
		cases++;
	}
	assert(other == 12);
	printf("PASS LPASS %d vote sequences, partial rollback, retry, shared votes, suspend and release\n", cases);
	return 0;
}
