// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#define HOUJI_POWER_TEST
struct device { int fault; };
struct regulator { int votes; };
static struct regulator analog = { 1 }, io = { 1 }, err, absent;
static unsigned int faults, lookups, delays;
#define IS_ERR(p) ((p) == &err || (p) == &absent)
#define PTR_ERR(p) ((p) == &err ? -517 : (p) == &absent ? -ENODEV : 0)
static struct regulator *devm_regulator_get_optional(struct device *dev, const char *name)
{
	lookups++;
	if (!strcmp(name, "avdd"))
		return dev->fault == 1 ? &err : dev->fault == 3 ? &absent : &analog;
	assert(!strcmp(name, "iovdd"));
	return dev->fault == 2 ? &err : dev->fault == 4 ? &absent : &io;
}
static void usleep_range(int lo, int hi)
{
	assert(lo == 3000 && hi == 3100 && analog.votes == 2 && io.votes == 1);
	delays++;
}
static int regulator_enable(struct regulator *r)
{
	assert(r->votes == 1);
	if (r == &io)
		assert(analog.votes == 2 && delays);
	if (faults & (r == &io ? 2U : 1U))
		return -EIO;
	r->votes++;
	return 0;
}
static int regulator_disable(struct regulator *r)
{
	assert(r->votes == 2);
	if (r == &analog)
		assert(io.votes == 1);
	if (faults & (r == &io ? 4U : 8U))
		return -EBUSY;
	r->votes--;
	return 0;
}
#include "houji-power.h"

int main(void)
{
	struct houji_rails rails = {0};
	struct device dev;

	for (int failure = 1; failure <= 4; failure++) {
		lookups = 0;
		dev.fault = failure;
		assert(houji_rails_get(&dev, &rails) == (failure <= 2 ? -517 : -ENODEV));
		assert(!rails.avdd && !rails.iovdd && lookups == (failure % 2 ? 1U : 2U));
		assert(houji_rails_set(&rails, true) == -ENODEV);
	}
	dev.fault = 0;
	assert(!houji_rails_get(&dev, &rails));
	for (unsigned int scenario = 0; scenario < 65536; scenario++) {
		delays = 0;
		for (unsigned int step = 0; step < 8; step++) {
			bool en = scenario & (1U << step);
			faults = (step & 1) ? (scenario >> 12) : (scenario >> 8) & 15;
			bool analog_before = rails.analog, io_before = rails.io;
			int rc = houji_rails_set(&rails, en);

			if (en) {
				bool fail = !io_before && ((!analog_before && (faults & 1)) || (faults & 2));
				assert(rc == (fail ? -EIO : 0));
			} else {
				bool fail = (io_before && (faults & 4)) || (analog_before && (faults & 8));
				assert(rc == (fail ? -EBUSY : 0));
			}
			assert(!rails.io || rails.analog);
			assert(analog.votes == 1 + rails.analog && io.votes == 1 + rails.io);
			if (!rc)
				assert(rails.analog == en && rails.io == en);
		}
		faults = 0;
		assert(!houji_rails_set(&rails, false));
		assert(analog.votes == 1 && io.votes == 1);
	}
	puts("PASS 4 missing or deferred supplies, 65536 power sequences, rollback, retry and foreign votes");
}
