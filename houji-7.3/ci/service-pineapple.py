#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Stage the older Pineapple RM client, with the public interfaces of ACK 7.3.6."""
from pathlib import Path
from hashlib import sha256
import re
import runpy
import subprocess as sp
import sys
import tempfile

here = Path(__file__).resolve().parent
groups = {"PRM": ["gh_rm_core", "gh_rm_iface"], "PIRQ": ["gh_arm", "irq", "reset"],
          "PMSG": ["gh_msgq"], "PBELL": ["gh_dbl"]}
transport = {"gunyah_rm_call", "gunyah_rm_notifier_register", "gunyah_rm_notifier_unregister"}
probe = r"""
static void pineapple_release_rm(void)
{
	gh_rm_core_initialized = false;
	if (peer_registered) {
		gh_rm_unregister_notifier(&gh_vm_status_nb);
		peer_registered = false;
	}
	cancel_work_sync(&gh_rm_get_svm_res_work);
	gh_rm_irq_domain = NULL;
	of_node_put(gh_rm_intc);
	gh_rm_intc = NULL;
	gh_rm_base_virq = 0;
	rm = NULL;
}

static int gh_rm_drv_probe(struct auxiliary_device *adev,
			   const struct auxiliary_device_id *adev_id)
{
	struct device *dev = &adev->dev;
	struct device_node *root __free(device_node) = of_find_node_by_path("/hypervisor");
	struct device_node *node __free(device_node) = NULL;
	u32 first;
	int ret;

	if (rm)
		return -EBUSY;
	if (!root || !dev->platform_data)
		return -ENODEV;
	node = of_get_compatible_child(root, "gunyah-resource-manager");
	if (!node || !of_device_is_available(node) ||
	    of_property_read_u32(node, "qcom,free-irq-start", &first) || first < 32 || first > 1019)
		return -ENODEV;
	gh_rm_intc = of_irq_find_parent(node);
	if (!gh_rm_intc)
		return -ENXIO;
	gh_rm_irq_domain = irq_find_host(gh_rm_intc);
	if (!gh_rm_irq_domain) {
		ret = -EPROBE_DEFER;
		goto release;
	}
	gh_rm_base_virq = first;
	rm = dev->platform_data;
	ret = gunyah_rm_notifier_register(rm, &gh_rm_core_notifier_blk);
	if (ret)
		goto release;
	ret = gh_vm_probe(dev, root);
	if (ret)
		goto unregister;
	return 0;

unregister:
	gunyah_rm_notifier_unregister(rm, &gh_rm_core_notifier_blk);
release:
	pineapple_release_rm();
	return ret;
}

static void gh_rm_drv_remove(struct auxiliary_device *adev)
{
	gunyah_rm_notifier_unregister(rm, &gh_rm_core_notifier_blk);
	pineapple_release_rm();
	idr_destroy(&gh_rm_call_idr);
}

"""


def core(text):
    def edit(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise ValueError(old)
        text = text.replace(old, new)

    edit('pr_debug("%s: idx:%d id_info %s\\n", __func__, i, info);', '')
    text = text.replace("vmname = %s", "vmname = %u")
    edit('u8 vm_status = vm_status_payload->vm_status;', 'u8 vm_status;')
    edit('if (cmd != GH_RM_NOTIF_VM_STATUS)', 'if (cmd != GH_RM_NOTIF_VM_STATUS || !data)')
    edit('switch (vm_status)', 'vm_status = vm_status_payload->vm_status;\n\tswitch (vm_status)')
    edit('gh_rm_get_vminfo(vm_name_index, &vm_info);', 'if (gh_rm_get_vminfo(vm_name_index, &vm_info))\n\t\t\tcontinue;')
    edit('pr_err("Failed to get vminfo of vmname = %u\\n", vm_name);', 'return NOTIFY_DONE;')
    edit("of_node_to_fwnode(gh_rm_intc)", "of_fwnode_handle(gh_rm_intc)")
    edit("struct device_node *node;\n\tstruct gh_vm_property", "struct device_node *node __free(device_node) = NULL;\n\tstruct gh_vm_property")
    assert text.count("of_find_compatible_node(hyp_root, NULL, ") == 2
    text = text.replace("of_find_compatible_node(hyp_root, NULL, ", "of_get_compatible_child(hyp_root, ")
    edit('ret = of_property_read_u32(node, "qcom,vmid", &vmid);',
         'if (!of_device_is_available(node))\n\t\treturn -ENODEV;\n\tret = of_property_read_u32(node, "qcom,vmid", &vmid);')
    edit('ret = of_property_read_u32(node, "qcom,owner-vmid", &owner_vmid);',
         '''if (!vmid || (u32)vmid >= GH_VMID_INVAL)
		return -EINVAL;
	ret = of_property_read_u32(node, "qcom,owner-vmid", &owner_vmid);
	if (ret && of_property_present(node, "qcom,owner-vmid"))
		return ret;''')
    i = text.index('\t\tret = of_property_read_string(node, "qcom,image-name"')
    j = text.index('\t\ttemp_property.vmid = vmid;', i)
    edit(text[i:j], '''		if (!owner_vmid || owner_vmid == vmid || (u32)owner_vmid >= GH_VMID_INVAL ||
		    of_property_read_string(node, "qcom,image-name", &vm_name))
			return -EINVAL;
		vm_name_index = gh_get_vm_name(vm_name);
		if (vm_name_index == GH_VM_MAX || vm_name_index == GH_PRIMARY_VM)
			return -EINVAL;
''')
    edit('int vmid, owner_vmid, ret;', 'u32 vmid, owner_vmid;\n\tint ret;')
    for label, count in (("GH_PRIMARY_VM", 2), ("vm_name_index", 1)):
        update = "gh_update_vm_prop_table("+label+", &temp_property);"
        assert text.count(update) == count
        text = text.replace(update, "ret = "+update+"\n\t\tif (ret)\n\t\t\treturn ret;")
    edit('static int gh_vm_probe(', 'static bool peer_registered;\n\nstatic int gh_vm_probe(')
    edit('\t\t/* check peer to see if any VM has been bootup */\n\t\tgh_vm_check_peer(dev, node);\n', '')
    edit('\t\tgh_rm_register_notifier(&gh_vm_status_nb);',
         '''		ret = gh_rm_register_notifier(&gh_vm_status_nb);
		if (ret)
			return ret;
		peer_registered = true;
		gh_vm_check_peer(dev, node);''')
    i = text.index("static int gh_rm_drv_probe(")
    j = text.index("static struct auxiliary_driver gh_rm_driver", i)
    edit(text[i:j], probe)
    return text


def stage(k, soc, out):
    src = soc/"drivers/virt/gunyah"
    arm = soc/"arch/arm64/gunyah"
    config = (soc/"arch/arm64/configs/vendor/pineapple_GKI.config").read_text().splitlines()
    modules = ("GH_ARM64_DRV", "GH_MSGQ", "GH_DBL", "GH_RM_DRV")
    assert all("CONFIG_"+m+"=m" in config for m in modules)
    assert "# CONFIG_GH_GUEST_POPS is not set" in config
    names = [name+".c" for parts in groups.values() for name in parts]
    for name in names+["gh_rm_drv_private.h", "gh_guest_pops.h", "hcall_dbl.h", "reset.h",
                       "include/linux/gunyah/gh_rm_drv.h", "include/linux/gunyah/gh_common.h"]:
        root = soc if name.startswith("include/") else arm if name in ("gh_arm.c", "irq.c", "reset.c", "reset.h") else src
        text = (root/name).read_text()
        text = text.replace("#include <linux/gunyah_rsc_mgr.h>", '#include "drivers/virt/gunyah/rsc_mgr.h"')
        text = text.replace("struct gh_rm *rm", "struct gunyah_rm *rm")
        if name.endswith(".h") and name != "hcall_dbl.h":
            text = text.replace("[0];", "[];")
        if name == "gh_rm_core.c":
            text = core(text)
        if name == "gh_rm_iface.c":
            text = text.replace("if (!_vmid && vm_name != GH_SELF_VM)",
                                "if (_vmid == GH_VMID_INVAL || (!_vmid && vm_name != GH_SELF_VM))")
            text = text.replace("gh_rm_call(", "gunyah_rm_call(")
            text = text.replace("void gh_reset_vm_prop_table_entry(", "static void gh_reset_vm_prop_table_entry(")
            text = re.sub(r"(?i)^.*invalid size received.*$", lambda m: m[0].replace("%u", "%zu"), text, flags=re.M)
            text = text.replace("Invalid GUID size=%d", "Invalid GUID size=%zu")
            for ptr in ("resp_payload", "resp"):
                text = text.replace('0x%llx %d\\n", __func__, '+ptr+', ret);', '%d\\n", __func__, ret);')
            i = text.index("\nint gh_rm_mem_append(")
            text = text[:i]+text[i:text.index("\n{", i)]+";\n"+text[i:]
        if name == "reset.c":
            text = text.replace("PSCI_SYSTEM_RESET2: %u", "PSCI_SYSTEM_RESET2: %zu")
        if name == "irq.c":
            text = text.replace("virq >= GIC_V3_SPI_MAX", "virq > GIC_V3_SPI_MAX")
            text = text.replace("__func__, virq);", "__func__, virq);\n\t\treturn -EINVAL;")
            text = text.replace("GIC_V3_SPI_MAX, GFP_KERNEL);", "GIC_V3_SPI_MAX - IRQ_OFFSET + 1, GFP_KERNEL);")
            text = text.replace("\t/* Get the next free vIRQ.", "\tif (base_virq < IRQ_OFFSET || base_virq > GIC_V3_SPI_MAX)\n\t\treturn -EINVAL;\n\n\t/* Get the next free vIRQ.")
            text = text.replace("return irq_create_fwspec_mapping(&fwspec);", "return irq_create_fwspec_mapping(&fwspec) ?: -ENXIO;")
        if name in ("gh_msgq.c", "gh_dbl.c"):
            text = text.replace("gh_error_remap(", "gunyah_error_remap(").replace("GH_ERROR_", "GUNYAH_ERROR_")
        if name == "gh_msgq.c":
            text = text.replace('#include "hcall_msgq.h"', '')
            # The receive hypercall has no flag argument. Blocking and
            # one-shot behavior are handled by the public caller.
            assert text.count("rx_flags") == 2
            text = text.replace("size_t *recv_size, u64 rx_flags)", "size_t *recv_size)")
            text = text.replace("recv_size, flags);", "recv_size);")
            text = text.replace("\t/* Discard the driver specific flags, and keep only HVC specifics */\n"
                                "\trx_flags &= GH_MSGQ_HVC_FLAGS_MASK;\n\n", "")
            assert "rx_flags" not in text and "tx_flags &= GH_MSGQ_HVC_FLAGS_MASK;" in text
            text = text.replace("\nstruct gh_msgq_cap_table *gh_msgq_alloc_entry(", "\nstatic struct gh_msgq_cap_table *gh_msgq_alloc_entry(")
            text = text.replace("struct gh_hcall_msgq_recv_resp resp = {};", "size_t received = 0;\n\tbool ready = false;")
            text = text.replace("struct gh_hcall_msgq_send_resp resp = {};", "bool ready = false;")
            text = text.replace("gh_hcall_msgq_", "gunyah_hypercall_msgq_")
            text = text.replace("buff_size, &resp);", "buff_size, &received, &ready);")
            text = text.replace("tx_flags, &resp);", "tx_flags, &ready);")
            text = text.replace("resp.recv_size", "received").replace("resp.not_full", "ready").replace("resp.not_empty", "ready")
        if name == "gh_dbl.c":
            text = text.replace("struct gh_hcall_dbl_send_resp send_resp;", "u64 sent = 0;")
            text = text.replace("gh_hcall_dbl_send(", "gunyah_hypercall_bell_send(").replace("&send_resp);", "&sent);")
            text = text.replace("send_resp.old_flags", "sent").replace("gh_hcall_dbl_mask(", "gunyah_hypercall_bell_set_mask(")
        path = out/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8", newline="\n")
    flags = ["-I$(src)/include", "-I$(src)", "-I"+str(k), "-I"+str(soc/"include"),
             "-I"+str(soc/"arch/arm64/include")]+["-DCONFIG_"+m+"_MODULE=1" for m in modules]
    (out/"Kbuild").write_text("ccflags-y += "+" ".join(flags)+"\n"+
        "obj-m += gh_arm_drv.o gh_rm_drv.o gh_msgq.o gh_dbl.o\n"+
        "gh_arm_drv-y := gh_arm.o irq.o reset.o\ngh_rm_drv-y := gh_rm_core.o gh_rm_iface.o\n",
        encoding="ascii", newline="\n")


def build(k, soc):
    ref = runpy.run_path(str(here/"service-rm.py"))
    ref["groups"].update(groups)
    digest = ref["owner"]["base"]["CONFIG"]
    assert sha256((k/".config").read_bytes()).hexdigest() == digest
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory)
        stage(k, soc, out)
        runpy.run_path(str(here/"test-service-pineapple.py"))["test"](out)
        goals = [part+".o" for parts in groups.values() for part in parts]
        sp.run(["make", "-s", "-k", "-j2", "ARCH=arm64", "LLVM=1", "M="+str(out), *goals],
               cwd=k, check=True)
        info = {key: ref["symbols"](out, key) for key in groups}
        needs, public = info["PRM"]
        deps = {"gh_get_irq", "gh_put_irq", "gh_msgq_populate_cap_info", "gh_msgq_reset_cap_info",
                "gh_dbl_populate_cap_info", "gh_dbl_reset_cap_info"}
        exported = set.union(*(api for _, api in info.values()))
        assert len(exported) == sum(len(api) for _, api in info.values()) == 83
        assert transport <= needs and needs & exported == deps
        assert not set.union(*(info[tag][0] for tag in ("PIRQ", "PMSG", "PBELL"))) & exported
        assert ref["owner"]["required"]-{"hyp_assign_table"} <= public
        assert {"gunyah_hypercall_msgq_send", "gunyah_hypercall_msgq_recv"} <= info["PMSG"][0]
        assert {"gunyah_hypercall_bell_send", "gunyah_hypercall_bell_set_mask"} <= info["PBELL"][0]
        assert "gh_msgq_vm_exit_notify" in info["PMSG"][1] and not list(out.rglob("*.ko"))
    assert sha256((k/".config").read_bytes()).hexdigest() == digest
    print("PASS four Pineapple groups, six internal imports, no link or device test.")


if __name__ == "__main__":
    build(*(Path(p).resolve() for p in sys.argv[1:]))
