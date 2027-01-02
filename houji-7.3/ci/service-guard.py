#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Apply the same temporary owner API on both sides of the object test."""
from pathlib import Path

api = {"mem_buf_bridge_hold", "mem_buf_bridge_drop"}
decl = """
int mem_buf_bridge_hold(struct dma_buf *buffer, const void *cookie);
void mem_buf_bridge_drop(struct dma_buf *buffer, const void *cookie);
"""
guard = """
/* Caller keeps its attachment mapped and holds the dma_buf until drop.
 * The reference CMA allocator reports RWX on normal HLOS allocations.
 * The bridge requests only RW and never modifies the underlying ACL.
 */
int mem_buf_bridge_hold(struct dma_buf *buffer, const void *cookie)
{
	struct mem_buf_vmperm *perm = to_mem_buf_vmperm(buffer);
	int rc = -EOPNOTSUPP;

	if (!cookie || IS_ERR_OR_NULL(perm))
		return -EINVAL;
	mutex_lock(&perm->lock);
	if (perm->dmabuf != buffer || perm->size != buffer->size ||
	    !perm->mapcount || perm->flags ||
	    perm->memparcel_hdl != MEM_BUF_MEMPARCEL_INVALID ||
	    perm->nr_acl_entries != 1 || !perm->vmids || !perm->perms ||
	    current_vmid != QCOM_SCM_VMID_HLOS || perm->vmids[0] != current_vmid ||
	    perm->current_vm_perms != perm->perms[0] ||
	    (perm->perms[0] != QCOM_SCM_PERM_RW && perm->perms[0] != QCOM_SCM_PERM_RWX))
		goto out;
	if (perm->bridge_cookie) {
		rc = -EBUSY;
		goto out;
	}
	perm->bridge_cookie = cookie;
	rc = 0;
out:
	mutex_unlock(&perm->lock);
	return rc;
}
EXPORT_SYMBOL_GPL(mem_buf_bridge_hold);

void mem_buf_bridge_drop(struct dma_buf *buffer, const void *cookie)
{
	struct mem_buf_vmperm *perm = to_mem_buf_vmperm(buffer);

	if (WARN_ON(!cookie || IS_ERR_OR_NULL(perm)))
		return;
	mutex_lock(&perm->lock);
	if (!WARN_ON(perm->dmabuf != buffer || perm->bridge_cookie != cookie))
		perm->bridge_cookie = NULL;
	mutex_unlock(&perm->lock);
}
EXPORT_SYMBOL_GPL(mem_buf_bridge_drop);
"""
deny = """	if (vmperm->bridge_cookie) {
		mutex_unlock(&vmperm->lock);
		return -EBUSY;
	}
"""


def change(path, edits):
    data = path.read_text()
    for old, new in edits:
        if data.count(old) != 1:
            raise ValueError("check owner or caller context "+old)
        data = data.replace(old, new)
    path.write_text(data, encoding="utf8", newline="\n")


def owner(dest):
    pos = "\tif (!validate_lend_mapcount(vmperm, arg)) {"
    mark = "EXPORT_SYMBOL_GPL(to_mem_buf_vmperm);"
    change(dest/"mem_buf_dma_buf.c", [
        ("#include <linux/highmem.h>", "#include <linux/highmem.h>\n#include <linux/firmware/qcom/qcom_scm.h>"),
        ("\tu32 mapcount;", "\tu32 mapcount;\n\tconst void *bridge_cookie;"),
        (pos, deny+pos),
        (mark, mark+"\n"+decl+guard)])


def caller(dest):
    change(dest/"smcinvoke.c", [
        ("perms_list[0] != QCOM_SCM_PERM_RW ||",
         "(perms_list[0] != QCOM_SCM_PERM_RW && perms_list[0] != QCOM_SCM_PERM_RWX) ||")])
    mark = "\tret = qcom_tzmem_shm_bridge_create(base, bytes, &link->handle);"
    drop = "\t\tdma_buf_put(link->buffer);"
    change(dest/"service-binding.h", [
        ("struct n3_binding {", decl+"\nstruct n3_binding {"),
        (mark, """	ret = mem_buf_bridge_hold(obj->dma_buf, link);
	if (!ret) {
		ret = qcom_tzmem_shm_bridge_create(base, bytes, &link->handle);
		if (ret)
			mem_buf_bridge_drop(obj->dma_buf, link);
	}"""),
        (drop, "\t\tmem_buf_bridge_drop(link->buffer, link);\n"+drop)])
