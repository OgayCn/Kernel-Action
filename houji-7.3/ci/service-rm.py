#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect the reference provider objects against the real Gunyah transport.
No firmware execution, registration, driver linking or config changes.
"""
from pathlib import Path
from hashlib import sha256
import runpy
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
owner = runpy.run_path(str(here/"service-owner.py"))
groups = {"RM": ("gh_rm_core", "gh_rm_iface", "gh_devices"), "BUFFER": ("secure_buffer",)}
assign = "qcom_scm_assign_mem_regions"
notify = "qcom_scm_assign_mem_notifier_register"
hyp = "hyp_assign_notifier_register"
transport = {"gunyah_rm_call", "gunyah_rm_notifier_register", "gunyah_rm_notifier_unregister"}


def stage(k, soc, out):
    gh = soc/"drivers/virt/gunyah"
    buf = soc/"drivers/soc/qcom"
    header = (soc/"include/linux/firmware/qcom/qcom_scm.h").read_text()

    def decl(start, end):
        if header.count(start) != 1:
            raise ValueError(start)
        i = header.index(start)
        j = header.index(end, i)
        return header[i:j+len(end)]+"\n"

    def edit(text, old, new):
        if text.count(old) != 1:
            raise ValueError(old)
        return text.replace(old, new)

    # Only copy the missing vendor types, inline record initializers and
    # declarations. The actual SCM operations must remain undefined.
    iface = decl("#define QCOM_SCM_VMID_SOCCP", "\n")
    iface += decl("struct qcom_scm_assign_mem_notifier_data {",
                  "int qcom_scm_assign_mem_notifier_unregister(struct notifier_block *nb);")
    records = decl("struct qcom_scm_current_perm_info {", "\n};")
    records += decl("struct qcom_scm_mem_map_info {", "\n};")
    for name in ("vmperm_info", "mem_map_info"):
        records += decl("static inline void qcom_scm_populate_"+name+"(", "\n}")
    records += decl("extern int\nqcom_scm_assign_mem_regions(", ";")
    assert 'gunyah_adev_init(rm, "gh_rm_core")' in (k/"drivers/virt/gunyah/rsc_mgr.c").read_text()
    for name in ("gh_rm_core.c", "gh_rm_iface.c", "gh_devices.c", "gh_rm_drv_private.h",
                 "secure_buffer.c", "trace_secure_buffer.h"):
        text = ((gh if name.startswith("gh_") else buf)/name).read_text()
        if name == "gh_rm_core.c":
            assert '"gunyah.gh_rm_core"' in text
            text = edit(text, "of_node_to_fwnode(gh_rm_intc)", "of_fwnode_handle(gh_rm_intc)")
            for lock in ("gh_rm_call_idr_lock", "gh_rm_send_lock"):
                assert text.count(lock) == 1
                text = edit(text, "static DEFINE_MUTEX("+lock+");", "")
        if name == "gh_rm_iface.c":
            i = text.index("\nint gh_rm_mem_append(")
            text = text[:i]+iface+text[i:text.index("\n{", i)]+";\n"+text[i:]
        if name == "secure_buffer.c":
            pos = '#include <linux/firmware/qcom/qcom_scm.h>\n'
            text = edit(text, pos, pos+records)
            text = edit(text, "nth_page(sg_page(sg), npages)", "pfn_to_page(page_to_pfn(sg_page(sg)) + npages)")
        if name == "trace_secure_buffer.h":
            text = edit(text, "#define TRACE_INCLUDE_PATH ../../drivers/soc/qcom/", "#define TRACE_INCLUDE_PATH .")
        (out/name).write_text(text, encoding="utf8", newline="\n")
    flags = ["-I$(src)", "-I"+str(k), "-I"+str(soc/"include"), "-I"+str(soc/"include/uapi"),
             "-DCONFIG_GH_RM_DRV_MODULE=1", "-DCONFIG_QCOM_SECURE_BUFFER_MODULE=1"]
    (out/"Kbuild").write_text("ccflags-y += "+" ".join(flags)+"\nobj-m += gh_rm_drv.o secure_buffer.o\n"+
                              "gh_rm_drv-y := "+" ".join(n+".o" for n in groups["RM"])+"\n",
                              encoding="ascii", newline="\n")


def symbols(folder, tag):
    used, defs, exports = set(), set(), set()
    for part in groups["BUFFER" if tag == "SPAN" else tag]:
        obj = folder/(part+".o")
        assert obj.read_bytes()[16:20] == b"\x01\x00\xb7\x00"
        nm = subprocess.check_output(["llvm-nm", "--format=posix", obj], text=True)
        imports = set()
        for line in nm.splitlines():
            name, kind, *_ = line.split()
            if kind == "U":
                imports.add(name)
            elif kind.isupper():
                defs.add(name)
            if name.startswith("__export_symbol_"):
                exports.add(name.removeprefix("__export_symbol_"))
        print(tag+"_IMPORTS", obj.name, *sorted(imports), flush=True)
        used.update(imports)
    need = used-defs-{"__this_module"}
    print(tag+"_EXPORTS", *sorted(exports))
    print(tag+"_EXTERNAL", *sorted(need))
    return need, exports


def build(k, soc):
    digest = owner["base"]["CONFIG"]
    assert sha256((k/".config").read_bytes()).hexdigest() == digest
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder)
        stage(k, soc, out)
        runpy.run_path(str(here/"service-batches.py"))["stage"](out)
        runpy.run_path(str(here/"test-service-batches.py"))["test"](out)
        goals = [part+".o" for parts in groups.values() for part in parts]
        subprocess.run(["make", "-s", "-k", "-j2", "ARCH=arm64", "LLVM=1", "M="+str(out), *goals],
                       cwd=k, check=True)
        rm, rp = symbols(out, "RM")
        buf, bp = symbols(out, "BUFFER")
        assert owner["required"] & rp == owner["required"]-{"hyp_assign_table"}
        assert {hyp, "hyp_assign_table"} <= bp and not bp & rp
        assert transport | {hyp, notify} <= rm and assign in buf
        assert not {notify, assign} & (bp | rp) and not list(out.rglob("*.ko"))
        with tempfile.TemporaryDirectory() as directory:
            variant = Path(directory)
            stage(k, soc, variant)
            for script in ("service-batches", "service-span"):
                runpy.run_path(str(here/(script+".py")))["stage"](variant)
            runpy.run_path(str(here/"test-service-span.py"))["test"](variant)
            subprocess.run(["make", "-s", "ARCH=arm64", "LLVM=1", "M="+str(variant), "secure_buffer.o"],
                           cwd=k, check=True)
            uses, public = symbols(variant, "SPAN")
            assert public == bp and assign not in uses and not list(variant.rglob("*.ko"))
            assert {"qcom_scm_assign_mem", "qcom_scm_is_available"} <= uses
            print("PASS separate contiguous span object, unchanged exports, no link or firmware calls.")
    assert sha256((k/".config").read_bytes()).hexdigest() == digest
    print("PASS seven RM operations and table provider, SCM imports still required. No link or firmware calls.")


if __name__ == "__main__":
    build(*(Path(p).resolve() for p in sys.argv[1:]))
