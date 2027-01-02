#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise actual GH memory notification dependencies of the staged owner."""
from pathlib import Path
import runpy
import subprocess as sp
import sys
import tempfile

here = Path(__file__).resolve().parent
change = runpy.run_path(str(here/"service-guard.py"))["change"]
api = {"gh_mem_notifier_register", "gh_mem_notifier_unregister"}
callbacks = {"gh_rm_register_notifier", "gh_rm_unregister_notifier"}


def stage(source, rm, owner):
    config = (source/"arch/arm64/configs/vendor/pineapple_GKI.config").read_text().splitlines()
    assert "CONFIG_GH_MEM_NOTIFIER=m" in config
    header = "include/linux/gunyah/gh_mem_notifier.h"
    (rm/header).write_bytes((source/header).read_bytes())
    notifier = rm/"gh_mem_notifier.c"
    notifier.write_bytes((source/"drivers/virt/gunyah/gh_mem_notifier.c").read_bytes())
    for directory in (rm, owner):
        change(directory/"Kbuild", [("ccflags-y += ", "ccflags-y += -DCONFIG_GH_MEM_NOTIFIER_MODULE=1 ")])
    with (rm/"Kbuild").open("a", encoding="ascii", newline="\n") as f:
        f.write("obj-m += gh_mem_notifier.o\n")
    # Wait for callbacks that already copied the handler before owner teardown.
    change(notifier, [
        ("#include <linux/slab.h>", "#include <linux/slab.h>\n#include <linux/srcu.h>\n\nDEFINE_STATIC_SRCU(gh_mem_readers);"),
        ("entry->data = NULL;\n\tmutex_unlock(&mem_notifier_entries_lock);",
         "entry->data = NULL;\n\tmutex_unlock(&mem_notifier_entries_lock);\n\tsynchronize_srcu(&gh_mem_readers);"),
        ("tag = gh_mem_notifier_get_tag(action, msg);",
         "if (!msg)\n\t\treturn NOTIFY_DONE;\n\ttag = gh_mem_notifier_get_tag(action, msg);"),
        ("gh_mem_notifier_handler handler = NULL;", "gh_mem_notifier_handler handler = NULL;\n\tint idx;"),
        ("mutex_lock(&mem_notifier_entries_lock);\n\tentry = &mem_notifier_entries[tag];\n\thandler =",
         "idx = srcu_read_lock(&gh_mem_readers);\n\tmutex_lock(&mem_notifier_entries_lock);\n"
         "\tentry = &mem_notifier_entries[tag];\n\thandler ="),
        ("handler(tag, action, data, msg);", "handler(tag, action, data, msg);\n\tsrcu_read_unlock(&gh_mem_readers, idx);")])
    change(owner/"mem-buf-dev.h", [("int mem_buf_dma_buf_init(void);",
                                    "int mem_buf_dma_buf_init(void);\nvoid mem_buf_dma_buf_exit(void);")])
    change(owner/"mem_buf_dma_buf.c", [
        ("static void *gh_rm_mem_notifier_cookie;", """#if !IS_ENABLED(CONFIG_GH_MEM_NOTIFIER)
#error Pineapple owner requires real memory notification support
#endif
static struct dentry *mem_buf_summary;
static void *gh_rm_mem_notifier_cookie;"""),
        ("return PTR_ERR(gh_rm_mem_notifier_cookie);", """int ret = PTR_ERR(gh_rm_mem_notifier_cookie);

		gh_rm_mem_notifier_cookie = NULL;
		return ret;"""),
        ('pr_err("Failed: gh_mem_notifier_register\\n");\n\t\tint ret', 'int ret'),
        ('debugfs_create_file("mem_buf_summary",', 'mem_buf_summary = debugfs_create_file("mem_buf_summary",'),
        ("int mem_buf_dma_buf_init(void)\n{", """void mem_buf_dma_buf_exit(void)
{
	gh_mem_notifier_unregister(gh_rm_mem_notifier_cookie);
	gh_rm_mem_notifier_cookie = NULL;
	debugfs_remove(mem_buf_summary);
	mem_buf_summary = NULL;
}

int mem_buf_dma_buf_init(void)
{""")])
    change(owner/"mem-buf-dev.c", [
        ("static int mem_buf_probe(struct platform_device *pdev)", """static DEFINE_MUTEX(mem_buf_probe_lock);

static int mem_buf_probe(struct platform_device *pdev)"""),
        ("#ifdef CONFIG_QCOM_MEM_BUF_IPA_RESERVE\n\tret = mem_buf_reserve_ipa(dev);",
         """	guard(mutex)(&mem_buf_probe_lock);
	if (mem_buf_dev)
		return -EBUSY;

#ifdef CONFIG_QCOM_MEM_BUF_IPA_RESERVE
	ret = mem_buf_reserve_ipa(dev);"""),
        ('\tret = mem_buf_dma_buf_init();\n\tif (ret)\n\t\treturn dev_err_probe(dev, ret, "mem_buf_dma_buf_init failed\\n");\n', ''),
        ("int ret, unused;", "int ret, unused;\n\tbool reserved = false;\n\tunsigned char capability;"),
        *[("mem_buf_capability = "+v+";", "capability = "+v+";") for v in
          ("MEM_BUF_CAP_SUPPLIER", "MEM_BUF_CAP_CONSUMER", "MEM_BUF_CAP_DUAL")],
        ("mem_buf_capability = 0;", "return -EINVAL;"),
        ('\t}\n\n\tret = mem_buf_vm_init(dev);', '\t\treserved = true;\n\t}\n\n\tret = mem_buf_vm_init(dev);'),
        ('\t\tdev_err(dev, "mem_buf_vm_init failed %d\\n", ret);\n\t\treturn ret;\n\t}\n\n\tmem_buf_dev = dev;\n\treturn 0;',
         """		dev_err(dev, "mem_buf_vm_init failed %d\\n", ret);
		goto release;
	}
	ret = mem_buf_dma_buf_init();
	if (ret) {
		mem_buf_vm_exit();
		goto release;
	}
	mem_buf_capability = capability;
	mem_buf_dev = dev;
	return 0;
release:
	if (reserved)
		of_reserved_mem_device_release(dev);
	return ret;"""),
        ('\tmem_buf_dev = NULL;\n}', """	guard(mutex)(&mem_buf_probe_lock);
	if (mem_buf_dev != &pdev->dev)
		return;
	mem_buf_dev = NULL;
	mem_buf_capability = 0;
	mem_buf_dma_buf_exit();
	mem_buf_vm_exit();
	if (of_property_present(pdev->dev.of_node, "memory-region"))
		of_reserved_mem_device_release(&pdev->dev);
}"""),
        ("\tmem_buf_vm_exit();\n\tplatform_driver_unregister(", "\tplatform_driver_unregister("),
        ("/* This returns an error if CONFIG_DEBUG_FS", "int ret;\n\n\t/* This returns an error if CONFIG_DEBUG_FS"),
        ("return platform_driver_register(&mem_buf_driver);", """ret = platform_driver_register(&mem_buf_driver);
	if (ret)
		debugfs_remove_recursive(mem_buf_debugfs_root);
	return ret;""")])
    ids = owner/"mem-buf-ids.c"
    # A VM is owned by the device core from device_initialize() onward.
    change(ids, [
        ("dev_set_name(dev, \"%s\", new_vm->name);",
         'ret = dev_set_name(dev, "%s", new_vm->name);\n\tif (ret)\n\t\tgoto err_xa_store;'),
        ("put_device(dev);\nerr_devt:\nerr_duplicate:", "put_device(dev);\n\treturn ret;\nerr_devt:\nerr_duplicate:\n\tkfree(new_vm);"),
        ("struct mem_buf_vm *vm;\n\tint ret;\n\n\tvm = kmemdup", "struct mem_buf_vm *vm;\n\n\tvm = kmemdup"),
        ("struct mem_buf_vm *vm, *self;\n\tint ret;", "struct mem_buf_vm *vm, *self;"),
        *[(f"ret = mem_buf_vm_add({v});\n\tif (ret) {{\n\t\tkfree({v});\n\t\treturn ret;\n\t}}\n\treturn 0;",
           f"return mem_buf_vm_add({v});") for v in ("vm", "self")],
        ('\t\treturn PTR_ERR(vm);\n\t}', '\t\treturn -ENODEV;\n\t}'),
        ('\t\treturn PTR_ERR(vm);\n\n\tself =', '\t\treturn -ENODEV;\n\n\tself ='),
        ("cdev_device_del(&vm->cdev, dev);", "cdev_device_del(&vm->cdev, dev);\n\tput_device(dev);"),
        ("static const struct file_operations mem_buf_vm_fops = {", "static const struct file_operations mem_buf_vm_fops = {\n\t.owner = THIS_MODULE,"),
        ("current_vmid = vmid;", """if (vmid != VMID_HLOS)
		return -EINVAL;
	current_vmid = vmid;""")])


def build(k, soc, source):
    pine = runpy.run_path(str(here/"service-pineapple.py"))
    ref = runpy.run_path(str(here/"service-rm.py"))
    bridge = runpy.run_path(str(here/"transport-owner.py"))
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        rm, owner = root/"pine", root/"owner"
        rm.mkdir()
        owner.mkdir()
        pine["stage"](k, source, rm)
        bridge["replies"](rm)
        bridge["stage"](k, soc, rm, owner)
        stage(source, rm, owner)
        runpy.run_path(str(here/"test-service-notify.py"))["test"](rm, owner)
        for key, path, units in (("NOTIFY", rm, ("gh_mem_notifier",)),
                                 ("SUBSCRIBER", owner, ref["owner"]["parts"])):
            sp.run(["make", "-s", "-j2", "ARCH=arm64", "LLVM=1", "M="+str(path),
                    *(n+".o" for n in units)], cwd=k, check=True)
            ref["groups"][key] = units
            need, public = ref["symbols"](path, key)
            if key == "NOTIFY":
                assert callbacks <= need and api == public
            else:
                assert api | ref["owner"]["required"] <= need
                assert {"mem_buf_bridge_hold", "mem_buf_bridge_drop"} <= public
        assert not list(root.rglob("*.ko"))
        print("PASS notifier and subscriber objects, no inline fallback, no link or runtime test.")


if __name__ == "__main__":
    build(*(Path(p).resolve() for p in sys.argv[1:]))
