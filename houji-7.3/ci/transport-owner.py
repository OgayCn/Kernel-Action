#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the owner and the RM provider with one descriptor layout."""
from pathlib import Path
import runpy

here = Path(__file__).resolve().parent
checks = """
static_assert(sizeof_field(struct gh_sgl_desc, n_sgl_entries) == 2);
static_assert(offsetof(struct gh_sgl_desc, sgl_entries) == 4);
static_assert(sizeof(struct gh_sgl_entry) == 16);
static_assert(sizeof(struct gh_acl_entry) == 4);
static_assert(offsetof(struct gh_acl_desc, acl_entries) == 4);
static_assert(offsetof(struct gh_notify_vmid_desc, vmid_entries) == 4);
static_assert(GH_RM_MEM_ACCEPT_VALIDATE_ACL_ATTRS == BIT(1));
static_assert(GH_RM_MEM_ACCEPT_MAP_IPA_CONTIGUOUS == BIT(4));
static_assert(GH_RM_MEM_ACCEPT_DONE == BIT(7));
"""


def stage(k, soc, rm, out):
    runpy.run_path(str(here/"service-owner.py"))["stage"](soc, out)
    guard = runpy.run_path(str(here/"service-guard.py"))
    guard["owner"](out)
    edit = guard["change"]
    edit(out/"Kbuild", [("ccflags-y += ", f"ccflags-y += -I{rm}/include -I{k} ")])
    edit(out/"mem-buf-dev-gh.c", [
        ('#include "mem-buf-ids.h"', '#include "mem-buf-ids.h"\n'+checks),
        ("gh_sgl_desc uses u32", "Pineapple gh_sgl_desc uses u16"),
        ('if (WARN(sgt->orig_nents > U32_MAX, "Too many sgl_entries\\n"))',
         'if (!sgt || !sgt->sgl || !sgt->orig_nents || sgt->orig_nents > U16_MAX)'),
        ('gh_sgl = kvmalloc(size, GFP_KERNEL);', 'gh_sgl = kvzalloc(size, GFP_KERNEL);'),
        ("size = offsetof(struct gh_acl_desc, acl_entries[nr_acl_entries]);\n\tgh_acl = kmalloc(size, GFP_KERNEL);",
         """if (!vmids || !perms || !nr_acl_entries || nr_acl_entries > U16_MAX)
		return ERR_PTR(-EINVAL);
	for (i = 0; i < nr_acl_entries; ++i)
		if (vmids[i] < 0 || vmids[i] >= GH_VMID_INVAL ||
		    perms[i] < 0 || perms[i] > U8_MAX)
			return ERR_PTR(-EINVAL);
	size = struct_size(gh_acl, acl_entries, nr_acl_entries);
	gh_acl = kzalloc(size, GFP_KERNEL);"""),
        ("if (!acl_desc || !__sgl_desc)", "if (!acl_desc || !__sgl_desc || op > U8_MAX)"),
        ("ret = mem_buf_vm_uses_gunyah(arg->vmids, arg->nr_acl_entries);",
         """if (!arg || arg->flags > U8_MAX || arg->label > U32_MAX)
		return -EINVAL;
	ret = mem_buf_vm_uses_gunyah(arg->vmids, arg->nr_acl_entries);""")])
    edit(out/"mem_buf_dma_buf.c", [
        ("vmid_desc->vmid_entries[0].vmid = vmperm->vmids[i];",
         """if (vmperm->vmids[i] < 0 || vmperm->vmids[i] >= GH_VMID_INVAL) {
			pr_err("Invalid VM identifier for notification\\n");
			continue;
		}
		vmid_desc->vmid_entries[0].vmid = vmperm->vmids[i];""")])


def replies(rm):
    edit = runpy.run_path(str(here/"service-guard.py"))["change"]
    path = rm/"gh_rm_iface.c"
    text = path.read_text()
    i = text.index("\t\tif (gh_rm_mem_accept_check_resp(resp_payload,")
    j = text.index("\t} while (resp_payload->flags & GH_MEM_ACCEPT_RESP_INCOMPLETE);", i)
    edit(path, [
        ("(acl_desc && !acl_desc->n_acl_entries) || !sgl_desc ||",
         "(!acl_desc->n_acl_entries || acl_desc->n_acl_entries > U16_MAX) || !sgl_desc ||"),
        ("sgl_desc->n_sgl_entries = gather->n_sgl_entries;",
         "sgl_desc->reserved = 0;\n\tsgl_desc->n_sgl_entries = gather->n_sgl_entries;"),
        (text[i:j], """		ret = gh_rm_mem_accept_check_resp(resp_payload, resp_payload_size, !!sgl_desc);
		if (ret) {
			if (resp_payload_size)
				kfree(resp_payload);
			goto err_rm_call;
		}
		if (!resp_payload_size)
			break;
		if (!resp_payload->n_sgl_entries ||
		    (!multi_call && (resp_payload->flags & GH_MEM_ACCEPT_RESP_INCOMPLETE))) {
			kfree(resp_payload);
			ret = -EINVAL;
			goto err_rm_call;
		}
		ret = gh_sgl_fragment_append(gather, (struct gh_sgl_desc *)resp_payload);
		if (ret) {
			kfree(resp_payload);
			goto err_rm_call;
		}
"""),
        ("if (resp_payload_size)\n\t\t\tkfree(resp_payload);\n\t}\n\n\tif (!sgl_desc) {",
         """if (resp_payload_size) {
			kfree(resp_payload);
			ret = -EINVAL;
			goto err_rm_call;
		}
	}

	if (!sgl_desc) {"""),
        ("struct gh_mem_accept_resp_payload *resp_payload;",
         "struct gh_mem_accept_resp_payload *resp_payload = NULL;")])
