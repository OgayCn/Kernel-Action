/* SPDX-License-Identifier: GPL-2.0-only */
/* What the display driver asks from the vendor SMMU driver. */
#ifndef _SDE_COMPAT_QCOM_IOMMU_UTIL_H
#define _SDE_COMPAT_QCOM_IOMMU_UTIL_H
#include <linux/device.h>
#include <linux/iommu.h>

#define IOMMU_FAULT_TRANSLATION			(1 << 2)
#define IOMMU_FAULT_PERMISSION			(1 << 3)
#define IOMMU_FAULT_EXTERNAL			(1 << 4)
#define IOMMU_FAULT_TRANSACTION_STALLED		(1 << 5)

enum sid_switch_direction { SID_ACQUIRE, SID_RELEASE };

/* Only used to enter and leave protected display, which is not supported. */
static inline int qcom_iommu_sid_switch(struct device *dev, enum sid_switch_direction dir)
{
	return -EOPNOTSUPP;
}

/* The upstream driver translates from the moment a domain is attached. */
static inline int qcom_iommu_enable_s1_translation(struct iommu_domain *domain)
{
	return 0;
}
#endif
