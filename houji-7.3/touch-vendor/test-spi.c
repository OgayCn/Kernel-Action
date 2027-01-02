// SPDX-License-Identifier: GPL-2.0-only
/* Execute actual Houji SPI glue with synthetic platform and devres operations. */
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define container_of(p,t,f) ((t *)((char *)(p) - offsetof(t,f)))
#define GFP_KERNEL 0
#define SPI_CONTROLLER_HALF_DUPLEX 1
#define SPI_CONTROLLER_NO_RX 2
#define SPI_CONTROLLER_NO_TX 4
#define SPI_MODE_0 0
#define PSU_REGULATOR 0
static int dt_spi_mode;
struct device { struct device *parent; int of_node; void *data; };
struct controller { int flags; };
struct spi_device { struct device dev; struct controller *controller; int bits_per_word, max_speed_hz; unsigned int mode; };
struct platform_device { struct device dev; };
struct spi_transfer { int state; };
struct syna_hw_pct_data { int pinctrl, pinctrl_state_active; };
struct syna_hw_interface {
	struct spi_device *pdev;
	struct syna_hw_pct_data bdata_pct;
	struct { int reset_gpiod, reset_on_state; } bdata_rst;
	struct { int irq_gpiod, irq_on_state, irq_en_mutex; } bdata_attn;
	struct { int spi_mode, io_mutex; } bdata_io;
	struct { int psu; } bdata_pwr;
};
struct houji_transport { struct syna_hw_interface hw; int power_lock, rails; };
static const struct syna_hw_interface houji_defaults = {0};
static unsigned int buf_size, xfer_count;
static struct spi_transfer *xfer;
static unsigned char *rx_buf, *tx_buf;
static struct platform_device *syna_spi_device;
static int houji_spi_claimed, step, fail, locks, added, rail, child, live;
static struct device *owner;
static struct { void (*fn)(void *); void *arg; } resources[64];
static int total;
static int fault(void) { return ++step == fail; }
static int of_machine_is_compatible(const char *s) { return !strcmp(s, "xiaomi,houji"); }
static int of_device_is_compatible(int n, const char *s) { return n && !strcmp(s, "xiaomi,houji-n3-tcm"); }
static int atomic_cmpxchg(int *p, int old, int val)
{
	int before = *p;
	if (before == old)
		*p = val;
	return before;
}
static void atomic_set_release(int *p, int v) { *p = v; }
static void remember(void (*fn)(void *), void *arg)
{
	assert(total < 64);
	resources[total].fn = fn;
	resources[total++].arg = arg;
}
static int devm_add_action_or_reset(struct device *d, void (*fn)(void *), void *arg)
{
	assert(d == owner);
	if (fault()) {
		fn(arg);
		return -ENOMEM;
	}
	remember(fn, arg);
	return 0;
}
static void dispose(void *mem)
{
	assert(live > 0);
	free(mem);
	live--;
}
static void *devm_kcalloc(struct device *d, unsigned int n, size_t size, int flags)
{
	assert(d == owner && !flags);
	if (fault())
		return NULL;
	void *mem = calloc(n, size);
	assert(mem);
	live++;
	remember(dispose, mem);
	return mem;
}
#define devm_kzalloc(d,n,f) devm_kcalloc(d,1,n,f)
static void devm_kfree(struct device *d, void *p)
{
	assert(d == owner);
	for (int i = total - 1; i >= 0; i--) {
		if (resources[i].fn == dispose && resources[i].arg == p) {
			resources[i].fn = NULL;
			dispose(p);
			return;
		}
	}
	assert(0);
}
static void release(void)
{
	assert(!added && !locks && !child && !owner->data);
	while (total) {
		int i = --total;
		if (resources[i].fn)
			resources[i].fn(resources[i].arg);
	}
	assert(!live && !rail && !houji_spi_claimed && !syna_spi_device);
	assert(!buf_size && !rx_buf && !tx_buf && !xfer && !xfer_count);
}
static int syna_spi_parse_dt(struct syna_hw_interface *hw, struct device *d)
{
	assert(d == owner);
	if (fault())
		return -517;
	hw->bdata_rst.reset_gpiod = hw->bdata_attn.irq_gpiod = 1;
	hw->bdata_pwr.psu = PSU_REGULATOR;
	hw->bdata_io.spi_mode = dt_spi_mode;
	return 0;
}
static int gpiod_is_active_low(int n) { return n && !fault(); }
static int spi_setup(struct spi_device *spi) { assert(spi->bits_per_word == 8); return fault() ? -EIO : 0; }
static int syna_tcm_pinctrl_init(struct syna_hw_interface *hw)
{
	hw->bdata_pct.pinctrl = hw->bdata_pct.pinctrl_state_active = 1;
	return fault() ? -517 : 0;
}
static int pinctrl_select_state(int p, int s) { assert(p && s); return fault() ? -EIO : 0; }
static int houji_rails_get(struct device *d, int *r)
{
	assert(d == owner && !rail);
	if (fault())
		return -517;
	*r = rail = 1;
	return 0;
}
static void houji_rails_cleanup(void *arg)
{
	assert(((struct houji_transport *)arg)->rails && rail && !added);
	rail = 0;
}
static struct platform_device *platform_device_alloc(const char *name, int id)
{
	assert(!child && !strcmp(name, "houji-tcm-child") && !id);
	if (fault())
		return NULL;
	child = 1;
	return calloc(1, sizeof(struct platform_device));
}
static void mutex_init(int *m) { assert(!*m); *m = 1; locks++; }
static void mutex_destroy(int *m) { assert(*m && !child); *m = 0; locks--; }
#define syna_pal_mutex_alloc mutex_init
#define syna_pal_mutex_free mutex_destroy
static void spi_set_drvdata(struct spi_device *s, void *p) { s->dev.data = p; }
static void *spi_get_drvdata(struct spi_device *s) { return s->dev.data; }
static int platform_device_add(struct platform_device *p)
{
	assert(owner->data && p->dev.parent == owner && rail && locks == 3);
	if (fault())
		return -EIO;
	added = 1;
	return 0;
}
static void platform_device_put(struct platform_device *p)
{
	assert(!added && child);
	free(p);
	child = 0;
}
static void platform_device_unregister(struct platform_device *p)
{
	assert(added && child && locks == 3 && rail && owner->data);
	added = 0;
	platform_device_put(p);
}
#include "houji-io.h"
#include "houji-spi.h"
int main(void)
{
	struct controller ctl = { 0 };
	struct spi_device spi = { .controller = &ctl, .max_speed_hz = 15000000 };

	owner = &spi.dev;
	assert(syna_spi_probe(&spi) == -ENODEV);
	owner->of_node = 1;
	for (int flags = 1; flags < 8; flags++) {
		ctl.flags = flags;
		assert(syna_spi_probe(&spi) == -EOPNOTSUPP && !houji_spi_claimed);
	}
	ctl.flags = 0;
	for (int bit = 0; bit < 32; bit++) {
		spi.mode = 1U << bit;
		assert(syna_spi_probe(&spi) == -EINVAL && !houji_spi_claimed);
	}
	spi.mode = 0;
	spi.max_speed_hz--;
	assert(syna_spi_probe(&spi) == -EINVAL && !houji_spi_claimed);
	spi.max_speed_hz++;
	for (dt_spi_mode = 3; dt_spi_mode; dt_spi_mode--) {
		assert(syna_spi_probe(&spi) == -EINVAL && !spi.bits_per_word);
		release();
	}
	puts("PASS 7 controller flag combinations, 32 SPI mode bits, clock and 3 vendor modes");
	for (int i = 1; i <= 12; i++) {
		step = 0;
		fail = i;
		assert(syna_spi_probe(&spi) < 0 && step == i);
		release();
		step = fail = 0;
		assert(!syna_spi_probe(&spi) && added);
		assert(syna_spi_probe(&spi) == -EBUSY);
		assert(syna_spi_alloc_mem(owner, 0, 10) == -EINVAL);
		assert(!syna_spi_alloc_mem(owner, 2, 16));
		for (int j = 1; j <= 3; j++) {
			unsigned char *rx = rx_buf, *tx = tx_buf;
			fail = step + j;
			assert(syna_spi_alloc_mem(owner, 2 + j, 64) == -ENOMEM);
			assert(rx_buf == rx && tx_buf == tx && buf_size == 16 && xfer_count >= 2);
			assert(!syna_spi_alloc_mem(owner, 2, 16));
		}
		fail = 0;
		assert(!syna_spi_alloc_mem(owner, 8, 128));
		syna_spi_remove(&spi);
		release();
	}
	puts("PASS 12 SPI failures with rebind, 36 transfer allocation failures, teardown and devres");
}
