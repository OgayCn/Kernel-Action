#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile individual unlinked objects only. Never load drivers or change the GKI config."""
from pathlib import Path
from hashlib import sha256
import argparse
import re
import subprocess as sp

VENDOR = "techpacks-conn/src/securemsm-kernel"
CORE = "drivers/firmware/qcom/si_core"
PARTS = {
    "xts": ["smci", "smci_kernel", "qseecom"],
    "si": ["si_core", "si_core_async", "si_core_helpers", "qcom_scm_invoke", "xts/mem-object"],
}
CONFIG = "67123fa9f0c036fb15d85822f30f46009c819fd7cad47764d324f2d83f046216"


def adapt(si, soc):
    def edit(file, old, new, count=1):
        path = si/file
        data = path.read_text()
        if data.count(old) != count:
            raise ValueError(file+": source drift")
        path.write_text(data.replace(old, new), encoding="utf8", newline="\n")

    shared = []
    for unit, signature in [
        ("si_core.c", "ssize_t release_show(struct kobject *kobj, struct kobj_attribute *attr, char *buf);"),
        ("si_core_async.c", "struct si_object *erase_si_object(u32 idx);"),
    ]:
        edit(unit, signature+"\n", "")
        shared.append(signature)
    edit("si_core.h", "struct qtee_callback;\n", "struct qtee_callback;\n\n"+"\n".join(shared)+"\n")
    edit("si_core_async.c", "\nvoid prepare_objects(", "\nstatic void prepare_objects(")
    edit("xts/mem-object.c", "\nint op_supported(", "\nstatic int op_supported(", 2)
    edit("si_core.c", "MODULE_IMPORT_NS(DMA_BUF);", 'MODULE_IMPORT_NS("DMA_BUF");')
    # Compile against the two original provider declarations only. Never shadow
    # the ACK SCM header, define substitute functions or claim link support.
    vendor = (soc/"include/linux/firmware/qcom/qcom_scm.h").read_text()
    decls = []
    for name in ("qcom_scm_invoke_smc", "qcom_scm_invoke_callback_response"):
        decl, = re.findall(r"^extern int "+name+r"\([^;{}]+\);", vendor, re.M)
        decls.append(decl)
        print("Requires external provider:", name, flush=True)
    include = "#include <linux/firmware/qcom/qcom_scm.h>"
    edit("qcom_scm_invoke.c", include, include+"\n\n"+"\n".join(decls))


def stage(vendor, soc, out):
    roots = {"xts": vendor/VENDOR/"smcinvoke/si_core_xts", "si": soc/CORE}
    out.mkdir()
    for key, root in roots.items():
        dest = out/key
        dest.mkdir()
        for filename in [root/(name+".c") for name in PARTS[key]] + sorted(root.rglob("*.h")):
            assert filename.is_file() and not filename.is_symlink()
            path = dest/filename.relative_to(root)
            path.parent.mkdir(exist_ok=True, parents=True)
            raw = filename.read_bytes()
            if path.name == "trace_smci.h":
                # The original TRACE_INCLUDE_PATH assumes the Android monorepo.
                old = b"../../../../vendor/qcom/opensource/securemsm-kernel/smcinvoke/si_core_xts"
                assert raw.count(old) == 1
                raw = raw.replace(old, b".")
            path.write_bytes(raw)
        includes = ["$(src)"]
        if key == "xts":
            includes += [str(vendor/VENDOR/d) for d in (".", "linux", "include/linux", "include/uapi",
                                                       "include/uapi/linux", "include")]
        else:
            includes.append("$(src)/xts")
        includes += [str(soc/"include"), str(soc/"include/uapi")]
        flags = ["-I"+p for p in includes]
        # Request the vendor header declarations for this compilation unit only.
        # Do not mistake a header's disabled-provider fallback for a working API.
        flags += ["-DCONFIG_QCOM_SI_CORE_MODULE=1", "-DCONFIG_QTEE_SHM_BRIDGE=1",
                  "-DCONFIG_QCOM_MEM_BUF_DEV_MODULE=1"]
        if key == "xts":
            flags += ["-DCONFIG_QCOM_SMCINVOKE=1", "-DCONFIG_QSEECOM_COMPAT=1"]
        (dest/"Kbuild").write_text("ccflags-y += "+" ".join(flags)+"\nobj-m += "+key+"_probe.o\n"+
                                  key+"_probe-y := "+" ".join(n+".o" for n in PARTS[key])+"\n",
                                  encoding="ascii", newline="\n")
    adapt(out/"si", soc)


def compile_objects(k, out):
    config = k/".config"
    assert sha256(config.read_bytes()).hexdigest() == CONFIG
    failed = []
    for key, parts in PARTS.items():
        dest = out/key
        goals = [n+".o" for n in parts]
        ret = sp.run(["make", "-s", "-k", "-j2", "-C", str(k), "ARCH=arm64", "LLVM=1",
                      "M="+str(dest), *goals])
        if ret.returncode:
            failed.append(key)
        for goal in goals:
            obj = dest/goal
            if not obj.exists():
                print("MISSING", key, goal, flush=True)
                failed.append(goal)
                continue
            head = obj.read_bytes()[:20]
            assert head[:6] == b"\x7fELF\x02\x01" and head[16:20] == b"\x01\0\xb7\0"
            print("OBJECT", key, goal, flush=True)
            names = sp.check_output(["llvm-nm", "-u", str(obj)], text=True)
            deps = sorted({line.split()[-1] for line in names.splitlines() if line.strip()})
            print("IMPORTS", key, goal, " ".join(deps), flush=True)
    assert sha256(config.read_bytes()).hexdigest() == CONFIG and not list(out.rglob("*.ko"))
    print("No modpost, module packaging, loading, firmware or device access.", flush=True)
    if failed:
        raise SystemExit("object build failed: "+", ".join(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("vendor", "soc", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--kernel", type=Path)
    args = parser.parse_args()
    stage(args.vendor.resolve(), args.soc.resolve(), args.out.resolve())
    if args.kernel:
        compile_objects(args.kernel.resolve(), args.out.resolve())
