// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#define SPI_CONTROLLER_HALF_DUPLEX 1
#define SPI_CONTROLLER_NO_RX 2
#define SPI_CONTROLLER_NO_TX 4
#define SPI_MODE_0 0
#define GPIOD_ASIS 0
#define GPIOD_IN 1
#define dev_err_probe(dev, ret, msg) (ret)
#define IS_ERR(x) ((x) < 0)
#define PTR_ERR(x) (x)
struct device { int unused; };
struct controller { int flags; };
struct spi_device {
	struct device dev;
	struct controller *controller;
	unsigned int mode, max_speed_hz;
	int bits_per_word;
};
struct houji_tcm_probe { int avdd, iovdd, reset, irq; };
static struct houji_tcm_probe fixture;
static int step, fail, error, outputs;

static int event(int n)
{
	assert(++step == n);
	return fail == n ? error : n;
}

static int devm_regulator_get_optional(struct device *dev, const char *name)
{
	assert(dev && (!strcmp(name, "avdd") || !strcmp(name, "iovdd")));
	return event(!strcmp(name, "avdd") ? 1 : 2);
}

static int devm_gpiod_get(struct device *dev, const char *name, int flags)
{
	assert(dev);
	if (!strcmp(name, "reset")) {
		assert(flags == GPIOD_ASIS);
		return event(3);
	}
	assert(!strcmp(name, "irq") && flags == GPIOD_IN);
	return event(4);
}

static int gpiod_is_active_low(int gpio)
{
	return event(gpio + 2) > 0;
}

static int gpiod_direction_output(int gpio, int value)
{
	assert(gpio == 3 && value == 1 && step == 6);
	outputs++;
	return event(7) < 0 ? error : 0;
}

static int spi_setup(struct spi_device *spi)
{
	assert(outputs == 1 && spi->bits_per_word == 8);
	return event(8) < 0 ? error : 0;
}

static int probe(struct spi_device *spi)
{
#include "bus.inc"
	return 0;
}

int main(void)
{
	struct controller ctl = { 0 };
	struct spi_device spi = { .controller = &ctl, .max_speed_hz = 15000000 };

	for (ctl.flags = 7; ctl.flags; ctl.flags--)
		assert(probe(&spi) == -EOPNOTSUPP && !step);
	for (int bit = 0; bit < 32; bit++) {
		spi.mode = 1U << bit;
		assert(probe(&spi) == -EINVAL && !step);
	}
	spi.mode = 0;
	spi.max_speed_hz++;
	assert(probe(&spi) == -EINVAL && !step);
	spi.max_speed_hz--;
	for (int pass = 0; pass < 2; pass++) {
		error = pass ? -517 : -ENODEV;
		for (fail = 1; fail <= 8; fail++) {
			step = outputs = 0;
			assert(probe(&spi) == ((fail == 5 || fail == 6) ? -EINVAL : error));
			assert(step == fail && outputs == (fail >= 7));
		}
	}
	step = outputs = fail = 0;
	ctl.flags = 1 << 4; /* MUST_TX is compatible with the N3 transfers. */
	assert(!probe(&spi) && step == 8 && outputs == 1);
	puts("PASS N3 built-in probe, 40 bus rejects, 16 pre-power faults and reset ordering");
}
