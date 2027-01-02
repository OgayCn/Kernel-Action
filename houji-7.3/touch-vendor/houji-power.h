/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef HOUJI_N3_POWER_H
#define HOUJI_N3_POWER_H

#ifndef HOUJI_POWER_TEST
#include <linux/delay.h>
#include <linux/regulator/consumer.h>
#endif

/* Serialized by the transport. Track only votes acquired by this consumer. */
struct houji_rails {
	struct regulator *avdd;
	struct regulator *iovdd;
	bool analog;
	bool io;
};

static int houji_rails_get(struct device *dev, struct houji_rails *rails)
{
	/* Both rails are mandatory. Optional lookup forbids dummy supplies. */
	struct regulator *analog = devm_regulator_get_optional(dev, "avdd");
	struct regulator *io;

	if (IS_ERR(analog))
		return PTR_ERR(analog);
	io = devm_regulator_get_optional(dev, "iovdd");
	if (IS_ERR(io))
		return PTR_ERR(io);
	rails->avdd = analog;
	rails->iovdd = io;
	return 0;
}

static int houji_rails_set(struct houji_rails *rails, bool enable)
{
	int ret;

	if (!rails->avdd || !rails->iovdd)
		return -ENODEV;
	if (enable) {
		if (rails->io)
			return 0;
		if (!rails->analog) {
			ret = regulator_enable(rails->avdd);
			if (ret)
				return ret;
			rails->analog = true;
		}
		usleep_range(3000, 3100);
		ret = regulator_enable(rails->iovdd);
		if (!ret) {
			rails->io = true;
			return 0;
		}
		if (!regulator_disable(rails->avdd))
			rails->analog = false;
		return ret;
	}
	if (rails->io) {
		ret = regulator_disable(rails->iovdd);
		if (ret)
			return ret;
		rails->io = false;
		usleep_range(3000, 3100);
	}
	if (rails->analog) {
		ret = regulator_disable(rails->avdd);
		if (ret)
			return ret;
		rails->analog = false;
	}
	return 0;
}
#endif
