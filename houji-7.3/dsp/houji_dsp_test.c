// SPDX-License-Identifier: GPL-2.0-only
/* CI only. Exercise the 7.3 remoteproc core on ARM64 virt with no DSP,
 * device firmware, DMA or platform MMIO. Never installed in the board tree.
 */
#include <linux/firmware.h>
#include <linux/module.h>
#include <linux/of.h>
#include "houji_dsp_boot.h"

struct test_dsp {
	struct houji_dsp_boot control;
	struct rproc *rp;
	unsigned int loads;
	unsigned int starts;
	unsigned int stops;
};

static struct device *parent;
static struct test_dsp units[2];
static bool ready;

static int ci_load(struct rproc *rp, const struct firmware *fw)
{
	struct test_dsp *unit = &units[rp == units[1].rp];
	static const char marker[] = "houji-virt-only";

	if (fw->size != sizeof(marker) - 1 ||
	    memcmp(fw->data, marker, sizeof(marker) - 1))
		return -EINVAL;
	unit->loads++;
	return 0;
}

static int ci_start(struct rproc *rp)
{
	struct test_dsp *unit = &units[rp == units[1].rp];

	if (++unit->starts == 1 && unit == &units[0])
		return -EIO;
	return 0;
}

static int ci_stop(struct rproc *rp)
{
	struct test_dsp *unit = &units[rp == units[1].rp];

	if (++unit->stops == 1 && unit == &units[0])
		return -EIO;
	return 0;
}

static const struct rproc_ops ci_ops = {
	.load = ci_load,
	.start = ci_start,
	.stop = ci_stop,
};

static void ci_cleanup(void)
{
	int i;

	for (i = 1; i >= 0; --i) {
		struct test_dsp *unit = &units[i];
		struct rproc *rp = unit->rp;

		if (!rp)
			continue;
		houji_dsp_unpublish(&unit->control);
		if (ready && (atomic_read(&rp->power) != i ||
			      unit->loads != (i ? 1 : 3) ||
			      unit->starts != (i ? 1 : 3) ||
			      unit->stops != (i ? 0 : 3)))
			pr_crit("CLOSURE_FAIL DSP lifecycle %d\n", i);
		pr_info("DSP_TEST unit=%d refs=%d load=%u start=%u stop=%u\n",
			i, atomic_read(&rp->power), unit->loads, unit->starts, unit->stops);
		rproc_del(rp);
		rproc_free(rp);
	}
	root_device_unregister(parent);
}

static int __init ci_init(void)
{
	static const char * const names[] = { "ci_adsp", "ci_cdsp" };
	int i, ret;

	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;
	parent = root_device_register("houji-ci-only");
	if (IS_ERR(parent))
		return PTR_ERR(parent);
	for (i = 0; i < 2; ++i) {
		struct test_dsp *unit = &units[i];
		struct rproc *rp;

		rp = rproc_alloc(parent, names[i], &ci_ops, "houji-ci-only.bin", 0);
		if (!rp) {
			ret = -ENOMEM;
			goto fail;
		}
		rp->auto_boot = false;
		ret = rproc_add(rp);
		if (ret) {
			rproc_free(rp);
			goto fail;
		}
		unit->rp = rp;
		/* Deliberately keep a separate reference on the second unit. */
		if (i) {
			ret = rproc_boot(rp);
			if (ret)
				goto fail;
		}
		ret = houji_dsp_publish(&unit->control, rp, names[i]);
		if (ret)
			goto fail;
	}
	ready = true;
	return 0;
fail:
	ci_cleanup();
	return ret;
}
module_init(ci_init);
module_exit(ci_cleanup);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Diskless virt remoteproc vote tests");
