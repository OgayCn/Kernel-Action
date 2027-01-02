/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef HOUJI_DSP_BOOT_H
#define HOUJI_DSP_BOOT_H

#include <linux/device.h>
#include <linux/kobject.h>
#include <linux/mutex.h>
#include <linux/remoteproc.h>
#include <linux/sysfs.h>

/* One independent boot reference for Android. No firmware name selection,
 * forced restart, or change to the PAS driver's normal auto-boot policy.
 */
struct houji_dsp_boot {
	struct mutex lock;
	struct rproc *rproc;
	struct kobject *dir;
	struct kobj_attribute attr;
	bool held;
};

static int houji_dsp_request(struct houji_dsp_boot *boot, bool start)
{
	struct rproc *rp = boot->rproc;
	int ret = 0;

	mutex_lock(&boot->lock);
	if (start != boot->held) {
		ret = start ? rproc_boot(rp) : rproc_shutdown(rp);
		if (!ret)
			boot->held = start;
	}
	if (!ret && start) {
		/* An existing power vote alone does not establish readiness.
		 * Keep a successful reference paired even during recovery.
		 */
		mutex_lock(&rp->lock);
		if (rp->state != RPROC_RUNNING || atomic_read(&rp->power) <= 0)
			ret = -EBUSY;
		mutex_unlock(&rp->lock);
	}
	mutex_unlock(&boot->lock);
	return ret;
}

static ssize_t houji_dsp_store(struct kobject *kobj, struct kobj_attribute *attr,
			       const char *buf, size_t count)
{
	struct houji_dsp_boot *boot = container_of(attr, struct houji_dsp_boot, attr);
	int ret;

	if (!(count == 1 || (count == 2 && buf[1] == '\n')) ||
	    (buf[0] != '0' && buf[0] != '1'))
		return -EINVAL;
	ret = houji_dsp_request(boot, buf[0] == '1');
	if (ret)
		return ret;
	return count;
}

static int houji_dsp_publish(struct houji_dsp_boot *boot, struct rproc *rp,
			     const char *name)
{
	int ret;

	mutex_init(&boot->lock);
	boot->rproc = rp;
	boot->held = false;
	sysfs_attr_init(&boot->attr.attr);
	boot->attr.attr.name = "boot";
	boot->attr.attr.mode = 0200;
	boot->attr.store = houji_dsp_store;
	boot->dir = kobject_create_and_add(name, kernel_kobj);
	if (!boot->dir)
		return -ENOMEM;
	ret = sysfs_create_file(boot->dir, &boot->attr.attr);
	if (ret) {
		kobject_put(boot->dir);
		boot->dir = NULL;
	}
	return ret;
}

static void houji_dsp_unpublish(struct houji_dsp_boot *boot)
{
	int ret;

	if (!boot->dir)
		return;
	/* Drain sysfs callbacks before dropping the reference and deleting rp. */
	sysfs_remove_file(boot->dir, &boot->attr.attr);
	kobject_put(boot->dir);
	boot->dir = NULL;
	ret = houji_dsp_request(boot, false);
	if (ret)
		dev_err(&boot->rproc->dev, "Android DSP shutdown failed: %d\n", ret);
}

#endif
