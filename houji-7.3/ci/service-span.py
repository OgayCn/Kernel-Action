#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Separate single-span fixture using only the public ACK assignment interface."""
from pathlib import Path

body = r"""
/* No new API. The original hyp_assign_table notifier must run first.
 * Reject anything requiring multiple calls, partial progress or a change
 * of the supplied ACL. The ACK implementation uses an int for next_vm.
 */
static int assign_one_span(struct sg_table *table, u32 *src, int nsrc,
			   int *ids, int *perms, int ndest)
{
	struct qcom_scm_current_perm_info *record;
	struct qcom_scm_mem_map_info span;
	struct qcom_scm_vmperm *dest;
	struct hyp_assign_debug_track *track;
	struct scatterlist *sg;
	size_t bytes = 0, record_size;
	phys_addr_t base;
	u64 orig = 0, next = 0;
	unsigned int i;
	int ret;

	if (!qcom_secure_buffer_dev || !qcom_scm_is_available())
		return -EPROBE_DEFER;
	if (!table || check_assignment_span(table, table->nents) ||
	    !src || !ids || !perms || nsrc <= 0 || ndest <= 0)
		return -EINVAL;
	if (nsrc > 31 || ndest > 31 || table->nents > BATCH_MAX_SECTIONS)
		return -EOPNOTSUPP;
	base = sg_phys(table->sgl);
	if (!base || !PAGE_ALIGNED(base))
		return -EINVAL;
	for_each_sg(table->sgl, sg, table->nents, i) {
		if (sg_phys(sg) != base + bytes || sg->length > BATCH_MAX_SIZE - bytes ||
		    sg->length > U64_MAX - base - bytes)
			return -EOPNOTSUPP;
		bytes += sg->length;
	}
	for (i = 0; i < nsrc; ++i) {
		if (src[i] >= 31 || (orig & BIT_ULL(src[i])))
			return -EOPNOTSUPP;
		orig |= BIT_ULL(src[i]);
	}
	for (i = 0; i < ndest; ++i) {
		if (ids[i] < 0 || ids[i] >= 31 || (next & BIT_ULL(ids[i])) ||
		    !perms[i] || (perms[i] & ~QCOM_SCM_PERM_RWX))
			return -EOPNOTSUPP;
		next |= BIT_ULL(ids[i]);
	}
	dest = kcalloc(ndest, sizeof(*dest), GFP_KERNEL);
	if (!dest)
		return -ENOMEM;
	for (i = 0; i < ndest; ++i) {
		dest[i].vmid = ids[i];
		dest[i].perm = perms[i];
	}
	record = populate_dest_info(ids, ndest, perms, &record_size);
	if (!record) {
		ret = -ENOMEM;
		goto free_dest;
	}
	track = alloc_debug_tracking(ids, perms, ndest);
#if IS_ENABLED(CONFIG_HYP_ASSIGN_DEBUG)
	if (!track) {
		ret = -ENOMEM;
		goto free_record;
	}
#endif
	qcom_scm_populate_mem_map_info(&span, base, bytes);
	check_debug_tracking(&span, sizeof(span), record, record_size);
	trace_hyp_assign_info(src, nsrc, ids, perms, ndest);
	ret = qcom_scm_assign_mem(base, bytes, &orig, dest, ndest);
	if (ret > 0 || (!ret && orig != next))
		ret = -EADDRNOTAVAIL;
	if (!ret) {
		update_debug_tracking(&span, sizeof(span), record, record_size, track);
		set_each_page_of_sg(table, table->nents,
				    (next & BIT_ULL(VMID_HLOS)) ? 0 : SECURE_PAGE_MAGIC);
	}
	put_track(track);
#if IS_ENABLED(CONFIG_HYP_ASSIGN_DEBUG)
free_record:
#endif
	kfree(record);
free_dest:
	kfree(dest);
	return ret;
}
"""


def stage(dest):
    path = dest/"secure_buffer.c"
    text = path.read_text()
    i = text.index("extern int\nqcom_scm_assign_mem_regions(")
    text = text[:i]+text[text.index(";", i)+1:]
    i = text.index("static unsigned int get_batches_from_sgl(")
    text = text[:i]+text[text.index("static inline void set_each_page_of_sg(", i):]
    i = text.index("static inline int _hyp_assign_table(")
    text = text[:i]+body+"\n"+text[text.index("static int hyp_assign_table_notify(", i):]
    i = text.index("\treturn _hyp_assign_table(")
    text = text[:i]+"""\treturn assign_one_span(table, source_vm_list, source_nelems,
			       dest_vmids, dest_perms, dest_nelems);"""+text[text.index(";", i)+1:]
    assert "qcom_scm_assign_mem_regions" not in text
    assert text.index("ret = hyp_assign_table_notify(") < text.index("return notifier_to_errno(ret);") < text.index("return assign_one_span(")
    path.write_text(text, encoding="utf8", newline="\n")
