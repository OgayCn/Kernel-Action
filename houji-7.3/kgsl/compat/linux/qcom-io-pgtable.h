/* SPDX-License-Identifier: GPL-2.0-only */
/* The vendor page table allocator, on top of the upstream one. */
#ifndef _KGSL_COMPAT_QCOM_IO_PGTABLE_H
#define _KGSL_COMPAT_QCOM_IO_PGTABLE_H
#include <linux/io-pgtable.h>
#include <linux/scatterlist.h>

#define QCOM_ARM_64_LPAE_S1 ARM_64_LPAE_S1
#define qcom_free_io_pgtable_ops(ops) free_io_pgtable_ops(ops)

struct qcom_io_pgtable_info {
	struct io_pgtable_cfg cfg;
};

static inline struct io_pgtable_ops *qcom_alloc_io_pgtable_ops(enum io_pgtable_fmt fmt,
		struct qcom_io_pgtable_info *info, void *cookie)
{
	return alloc_io_pgtable_ops(fmt, &info->cfg, cookie);
}

static inline size_t qcom_arm_lpae_unmap_pages(struct io_pgtable_ops *ops, unsigned long iova,
		size_t pgsize, size_t pgcount, struct iommu_iotlb_gather *gather)
{
	return ops->unmap_pages(ops, iova, pgsize, pgcount, gather);
}

/* Largest block that fits the alignment of both addresses and the size. */
static inline size_t kgsl_compat_pgsize(unsigned long bitmap, unsigned long iova,
		phys_addr_t pa, size_t size)
{
	unsigned long sizes = bitmap & GENMASK(__fls(size), 0);

	if (iova | pa)
		sizes &= GENMASK(__ffs(iova | pa), 0);
	return sizes ? BIT(__fls(sizes)) : 0;
}

static inline int qcom_arm_lpae_map_sg(struct io_pgtable_ops *ops, unsigned long iova,
		struct scatterlist *sgl, unsigned int nents, int prot, gfp_t gfp, size_t *mapped)
{
	unsigned long bitmap = io_pgtable_ops_to_pgtable(ops)->cfg.pgsize_bitmap;
	struct scatterlist *sg;
	int i;

	*mapped = 0;
	for_each_sg(sgl, sg, nents, i) {
		phys_addr_t pa = sg_phys(sg);
		size_t left = sg->length;

		while (left) {
			size_t pgsize = kgsl_compat_pgsize(bitmap, iova, pa, left), done = 0;
			int ret;

			if (!pgsize)
				return -EINVAL;
			ret = ops->map_pages(ops, iova, pa, pgsize, 1, prot, gfp, &done);
			*mapped += done;
			if (ret)
				return ret;
			iova += pgsize;
			pa += pgsize;
			left -= pgsize;
		}
	}
	return 0;
}
#endif
