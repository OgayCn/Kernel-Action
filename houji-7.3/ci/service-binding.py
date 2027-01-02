#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Stage a separate, unlinked N3 object with the native binding lifecycle."""
from pathlib import Path


def stage(dest):
    path = dest/"smcinvoke.c"
    src = path.read_text()

    def replace(old, new):
        nonlocal src
        if src.count(old) != 1:
            raise ValueError("review binding site "+old)
        src = src.replace(old, new)

    def block(start, new, stop="\n}"):
        i = src.index(start)
        j = src.index(stop, i)+len(stop)
        replace(src[i:j], new)

    block("struct bridge_deregister {", "", "\n};")
    block("struct smcinvoke_shmbridge_deregister_pending_list {", "", "\n};")
    replace("static LIST_HEAD(g_bridge_postprocess);", "")
    replace("uint64_t shmbridge_handle;", "struct n3_binding *binding;")
    replace("\tif (mem_obj->map_pending)", """	if (!kref_read(&mem_obj->mem_regn_ref_cnt))
		return OBJECT_ERROR_BADOBJ;
	if (mem_obj->map_pending)""")
    # Last region release may occur while the global lock is dropped.
    # The mapping reference keeps the object on the list in that case.
    block("\t\tif (!find_mem_obj_locked(mem_obj->mem_region_id,", """		if (!kref_read(&mem_obj->mem_regn_ref_cnt) ||
		    find_mem_obj_locked(mem_obj->mem_region_id, SMCINVOKE_MEM_RGN_OBJ) != mem_obj) {
			ret = OBJECT_ERROR_BADOBJ;
			goto out;
		}""", "\n\t\t}")
    block("static void smcinvoke_shmbridge_post_process(void)", '#include "service-binding.h"')
    (dest/"service-binding.h").write_bytes(Path(__file__).with_suffix(".h").read_bytes())
    block("static inline void free_mem_obj_locked(", """static inline void free_mem_obj_locked(struct smcinvoke_mem_obj *mem_obj)
{
	struct dma_buf *buffer = mem_obj->dma_buf;

	list_del(&mem_obj->list);
	kfree(mem_obj->server);
	kfree(mem_obj);
	mutex_unlock(&g_smcinvoke_lock);
	dma_buf_put(buffer);
	mutex_lock(&g_smcinvoke_lock);
}""")
    replace("\tmem_obj->p_addr_len = 0;", "\tn3_unbind(mem_obj);\n\tmem_obj->p_addr_len = 0;")
    replace("  int tz_perm = PERM_READ|PERM_WRITE;\n", "")
    block("  ret = qtee_shmbridge_register(", "  ret = n3_bind(mem_obj, phys, size);\nexit:", "\nexit:")
    # Consume the wakeup before draining the queue. A concurrent release
    # or a deferred retry may have published another wakeup while running.
    sleep = "\t\tatomic_set(&smcinvoke_wrk_trd->postprocess_kthread_state,\n\t\t\tPOST_KT_SLEEP);"
    replace(sleep, "")
    switch = "\t\tswitch (smcinvoke_wrk_trd->type) {"
    replace(switch, sleep+"\n"+switch)
    for marker in ("qtee_shmbridge_register(", "qtee_shmbridge_deregister(", "shmbridge_handle",
                   "g_bridge_postprocess"):
        assert marker not in src
    path.write_text(src, encoding="utf8", newline="\n")
