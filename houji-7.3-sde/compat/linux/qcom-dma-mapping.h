/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * The vendor DMA attributes use bits upstream gives another meaning or none.
 * They only ask for optimisations or for protected display: request nothing.
 */
#ifndef _SDE_COMPAT_QCOM_DMA_MAPPING_H
#define _SDE_COMPAT_QCOM_DMA_MAPPING_H
#include <linux/dma-mapping.h>
#define DMA_ATTR_DELAYED_UNMAP			0
#define DMA_ATTR_NO_DELAYED_UNMAP		0
#define DMA_ATTR_QTI_SMMU_PROXY_MAP		0
#define DMA_ATTR_IOMMU_USE_UPSTREAM_HINT	0
#define DMA_ATTR_IOMMU_USE_LLC_NWA		0
#endif
