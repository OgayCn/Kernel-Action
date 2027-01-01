// SPDX-License-Identifier: GPL-2.0-only
/* Host-only resource model. No I2C, power, firmware or secure operations. */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>

#define GPIO_OUTPUT 1
#define GPIO_HIGH 2
#define GPIO_IRQ 4
#define IRQF_TRIGGER_RISING 1
#define IRQ_HANDLED 1
#define NFC_STATE_UNKNOWN 0
#define pr_err(...) ((void)0)
#define pr_debug(...) ((void)0)
typedef int irqreturn_t;
struct platform_gpio { unsigned int irq, ven, clkreq, dwl_req; };
struct nfc_dev {
	struct { struct platform_gpio gpio; } configs;
	bool post_init_done;
	unsigned int owned_dwl;
	int clkreq_irq, nfc_state;
};

static int step, fail_at;
static bool pins[256];
static struct nfc_dev *route[256];

static bool fail(void) { return ++step == fail_at; }
static bool gpio_is_valid(unsigned int pin) { return pin < 256; }
static int gpio_request(unsigned int pin, const char *name)
{
	if (fail() || pins[pin])
		return -EBUSY;
	pins[pin] = true;
	return 0;
}
static int gpio_direction_output(unsigned int pin, int level)
{
	assert(pins[pin] && !level);
	return fail() ? -EIO : 0;
}
static int gpio_direction_input(unsigned int pin)
{
	assert(pins[pin]);
	return fail() ? -EIO : 0;
}
static int gpio_to_irq(unsigned int pin)
{
	assert(pins[pin]);
	if (fail())
		return -ENODEV;
	return fail() ? 0 : (int)pin + 400;
}
static void gpio_free(unsigned int pin)
{
	assert(gpio_is_valid(pin) && pins[pin] && !route[pin]);
	pins[pin] = false;
}
static int request_irq(int irq, irqreturn_t (*handler)(int, void *),
		       int flags, const char *name, struct nfc_dev *dev)
{
	unsigned int pin = dev->configs.gpio.clkreq;

	assert(pins[pin] && !route[pin] && irq == (int)pin + 400);
	assert(flags == IRQF_TRIGGER_RISING && handler(irq, dev) == IRQ_HANDLED);
	if (fail())
		return -EBUSY;
	route[pin] = dev;
	return 0;
}
static void free_irq(int irq, struct nfc_dev *dev)
{
	assert(irq >= 400 && irq < 656 && route[irq - 400] == dev);
	route[irq - 400] = NULL;
}
static int nfcc_hw_check(struct nfc_dev *dev)
{
	assert(route[dev->configs.gpio.clkreq] == dev);
	dev->configs.gpio.dwl_req = -EINVAL;
	if (fail())
		return -EIO;
	dev->nfc_state = fail() ? NFC_STATE_UNKNOWN : 1;
	return 0;
}

#include "route.inc"

static void clean(void)
{
	for (int i = 0; i < 256; i++)
		assert(!pins[i] && !route[i]);
}

int main(void)
{
	int cases = 0;

	assert(nfc_post_init(NULL) == -ENODEV);
	for (int extra = 0; extra <= 1; extra++) {
		for (int fault = 0; fault <= 9 + 2 * extra; fault++) {
			struct nfc_dev a = { .configs.gpio = {75, 34, 35, extra ? 36 : -EINVAL} };
			struct nfc_dev b = { .configs.gpio = {175, 134, 135, -EINVAL} };

			fail_at = fault;
			step = 0;
			pins[75] = true;
			int ret = nfc_post_init(&a);

			if (fault) {
				assert(ret < 0 && !a.post_init_done && pins[75]);
				gpio_free_all(&a);
				clean();
				fail_at = 0;
				pins[75] = true;
				assert(!nfc_post_init(&a));
			} else {
				assert(!ret && step == 9 + 2 * extra);
			}
			int before = step;

			assert(!nfc_post_init(&a) && step == before);
			pins[175] = true;
			assert(!nfc_post_init(&b) && route[135] == &b);
			assert(route[35] == &a && a.post_init_done);
			gpio_free_all(&a);
			assert(!a.post_init_done && route[135] == &b);
			gpio_free_all(&b);
			clean();
			cases++;
		}
	}
	printf("PASS %d CLKREQ cases with retry, duplicate init, two devices and release\n", cases);
	return 0;
}
