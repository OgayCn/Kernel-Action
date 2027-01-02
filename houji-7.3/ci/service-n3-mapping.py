#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""N3: validate the complete ordinary DMA range before a mapping is published."""

span = r"""
static int smci_check_range(struct sg_table *table, size_t bytes, u64 *address)
{
	struct scatterlist *sg;
	unsigned int i;
	u64 base, next;
	size_t total = 0;

	if (!table || !table->sgl || table->nents != 1 || !table->orig_nents ||
	    !bytes || !PAGE_ALIGNED(bytes) || sg_dma_len(table->sgl) != bytes)
		return -EINVAL;
	base = sg_dma_address(table->sgl);
	if (!base || !PAGE_ALIGNED(base) || bytes > U64_MAX - base)
		return -EINVAL;

	/* A single DMA segment can be a coalesced IOVA, not a linear
	 * physical range. This client supports only identity DMA.
	 */
	next = base;
	for_each_sgtable_sg(table, sg, i) {
		if (!sg_page(sg) || !sg->length || sg->length > bytes - total ||
		    sg_phys(sg) != next)
			return -EINVAL;
		next += sg->length;
		total += sg->length;
	}
	if (total != bytes)
		return -EINVAL;
	*address = base;
	return 0;
}
"""


def adjust(text):
    def edit(a, b):
        nonlocal text
        if text.count(a) != 1:
            raise ValueError("check N3 mapping: "+a)
        text = text.replace(a, b)

    edit("\tuint64_t p_addr;\n\tsize_t p_addr_len;", "\tbool map_pending;\n\tuint64_t p_addr;\n\tsize_t p_addr_len;")
    edit("\tif (mem_obj->buf_attach)\n\t\tdma_buf_detach(mem_obj->dma_buf, mem_obj->buf_attach);",
         "\tif (mem_obj->buf_attach)\n\t\tdma_buf_detach(mem_obj->dma_buf, mem_obj->buf_attach);\n"
         "\tmem_obj->sgt = NULL;\n\tmem_obj->buf_attach = NULL;")
    sig = "static int smcinvoke_create_bridge(struct smcinvoke_mem_obj *mem_obj)"
    edit(sig, span+"\n"+sig[:-1]+", u64 phys, size_t size)")
    edit("  phys_addr_t phys = mem_obj->p_addr;\n  size_t size = mem_obj->p_addr_len;\n", "")
    # Do not infer or expand permissions of an imported buffer.
    edit("""  if (mem_buf_dma_buf_exclusive_owner(dmabuf))
    perms_list[0] = PERM_READ | PERM_WRITE;""",
         """  if (!vmid_list || !perms_list || nelems != 1 ||
      vmid_list[0] != QCOM_SCM_VMID_HLOS || perms_list[0] != QCOM_SCM_PERM_RW ||
      !mem_buf_dma_buf_exclusive_owner(dmabuf)) {
    ret = -EOPNOTSUPP;
    goto exit;
  }""")
    edit("\tif (!mem_obj->p_addr) {\n\t\tkref_init(&mem_obj->mem_map_obj_ref_cnt);",
         """	if (mem_obj->map_pending)
		return OBJECT_ERROR_BUSY;
	if (!mem_obj->p_addr) {
		u64 address;
		size_t length = mem_obj->dma_buf->size;

		kref_init(&mem_obj->mem_map_obj_ref_cnt);""")
    start = text.index("\t\t/* contiguous only => nents=1 */")
    end = text.index("\n\t\t/* Increase reference count", start)
    edit(text[start:end], """		if (smci_check_range(sgt, length, &address)) {
			ret = OBJECT_ERROR_INVALID;
			goto out;
		}
		mem_obj->map_pending = true;
""")
    edit("ret = smcinvoke_create_bridge(mem_obj);", "ret = smcinvoke_create_bridge(mem_obj, address, length);")
    edit("\t\tmutex_lock(&g_smcinvoke_lock);\n\t\tkref_put(&mem_obj->mem_map_obj_ref_cnt, del_mem_map_obj_locked);",
         "\t\tmutex_lock(&g_smcinvoke_lock);\n\t\tmem_obj->map_pending = false;\n"
         "\t\tkref_put(&mem_obj->mem_map_obj_ref_cnt, del_mem_map_obj_locked);")
    edit("\t\tmem_obj->mem_map_obj_id = next_mem_map_obj_id_locked();",
         "\t\tmem_obj->p_addr = address;\n\t\tmem_obj->p_addr_len = length;\n"
         "\t\tmem_obj->mem_map_obj_id = next_mem_map_obj_id_locked();")
    return text
