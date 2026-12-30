/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * The vendor SMMU driver exports these; read the same values from the
 * upstream driver's domain structure.
 */
#ifndef _KGSL_COMPAT_QCOM_IOMMU_UTIL_H
#define _KGSL_COMPAT_QCOM_IOMMU_UTIL_H
#include <linux/adreno-smmu-priv.h>
#include <linux/iommu.h>
#include "arm-smmu.h"

/* Causes the vendor SMMU driver adds to the upstream READ/WRITE flags. */
#define IOMMU_FAULT_TRANSLATION			(1 << 2)
#define IOMMU_FAULT_PERMISSION			(1 << 3)
#define IOMMU_FAULT_EXTERNAL			(1 << 4)
#define IOMMU_FAULT_TRANSACTION_STALLED		(1 << 5)

#define IO_PGTABLE_QUIRK_QCOM_USE_LLC_NWA	0

#define QCOM_IOMMU_FAULT_MODEL_NON_FATAL	BIT(0)
#define QCOM_IOMMU_FAULT_MODEL_NO_STALL		BIT(2)

static inline struct arm_smmu_domain *kgsl_smmu_domain(struct iommu_domain *d)
{
	return container_of(d, struct arm_smmu_domain, domain);
}
static inline int qcom_iommu_get_context_bank_nr(struct iommu_domain *d)
{
	return kgsl_smmu_domain(d)->smmu ? kgsl_smmu_domain(d)->cfg.cbndx : -EINVAL;
}
static inline int qcom_iommu_get_asid_nr(struct iommu_domain *d)
{
	return kgsl_smmu_domain(d)->smmu ? kgsl_smmu_domain(d)->cfg.asid : -EINVAL;
}
/* Upstream reports faults and carries on, which is what NON_FATAL asks for. */
static inline int qcom_iommu_set_fault_model(struct iommu_domain *d, int m) { return 0; }
static inline int qcom_iommu_set_secure_vmid(struct iommu_domain *d, int v) { return -EOPNOTSUPP; }
static inline void qcom_skip_tlb_management(struct device *dev, bool skip) { }
#endif
