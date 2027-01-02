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
    "separate": ["smci", "smci_kernel", "qseecom"],
    "proxy": ["qseecom_proxy"],
    "si": ["si_core", "si_core_async", "si_core_helpers", "qcom_scm_invoke", "xts/mem-object"],
}
PARTS["si_proxy"] = PARTS["si"].copy()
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
    if si.name == "si_proxy":
        # The API carries the same 32 result bits through an unsigned pointer.
        edit("si_core.c", "ret = qseecom_process_listener_from_smcinvoke(result,",
             "ret = qseecom_process_listener_from_smcinvoke((uint32_t *)result,")
    # The object result and the transport response are independent. The
    # inbound callback path above this block keeps its normal dispatch.
    marker = "\n#endif\n\n\t\t\tif (!*result) {\n\t\t\t\tret = update_args(u, oic);"
    edit("si_core.c", marker,
         "\n#endif\n\t\t\t/* Only a final response can carry output. Ownership has transferred. */"
         "\n\t\t\tif (ret || response_type) {"
         "\n\t\t\t\tret = -ENODEV;"
         "\n\t\t\t\tbreak;"
         "\n\t\t\t}"+marker.removeprefix("\n#endif"))
    # On transport failure a provider need not populate response_type.
    edit("qcom_scm_invoke.c", "oic->flags, i, *response_type, ret);",
         "oic->flags, i, ret ? ~0ULL : *response_type, ret);")
    edit("qcom_scm_invoke.c", "\t\tmsleep(SCM_EBUSY_WAIT_MS);",
         "\t\tif (i + 1 < SCM_EBUSY_MAX_RETRY)\n\t\t\tmsleep(SCM_EBUSY_WAIT_MS);")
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
    xts = vendor/VENDOR/"smcinvoke/si_core_xts"
    roots = {"xts": xts, "separate": xts, "proxy": soc/"drivers/misc",
             "si": soc/CORE, "si_proxy": soc/CORE}
    out.mkdir()
    for key, root in roots.items():
        dest = out/key
        dest.mkdir()
        headers = [] if key == "proxy" else sorted(root.rglob("*.h"))
        for filename in [root/(name+".c") for name in PARTS[key]] + headers:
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
        if key in ("xts", "separate"):
            includes += [str(vendor/VENDOR/d) for d in (".", "linux", "include/linux", "include/uapi",
                                                       "include/uapi/linux", "include")]
        elif key in ("si", "si_proxy"):
            includes.append("$(src)/xts")
        includes += [str(soc/"include"), str(soc/"include/uapi")]
        flags = ["-I"+p for p in includes]
        # Request the vendor header declarations for this compilation unit only.
        # Do not mistake a header's disabled-provider fallback for a working API.
        flags += ["-DCONFIG_QCOM_SI_CORE_MODULE=1", "-DCONFIG_QTEE_SHM_BRIDGE=1",
                  "-DCONFIG_QCOM_MEM_BUF_DEV_MODULE=1"]
        if key in ("xts", "separate"):
            flags += ["-DCONFIG_QCOM_SMCINVOKE=1", "-DCONFIG_QSEECOM_COMPAT=1"]
        if key in ("separate", "proxy", "si_proxy"):
            flags += ["-DCONFIG_QSEECOM_PROXY_MODULE=1"]
        (dest/"Kbuild").write_text("ccflags-y += "+" ".join(flags)+"\nobj-m += "+key+"_probe.o\n"+
                                  key+"_probe-y := "+" ".join(n+".o" for n in PARTS[key])+"\n",
                                  encoding="ascii", newline="\n")
    for key in ("si", "si_proxy"):
        adapt(out/key, soc)


def compile_objects(k, out):
    config = k/".config"
    assert sha256(config.read_bytes()).hexdigest() == CONFIG
    failed = []
    exports, imports, defined = {}, {}, {}
    for key, parts in PARTS.items():
        exports[key], imports[key], defined[key] = set(), set(), set()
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
            imports[key].update(deps)
            symbols = sp.check_output(["llvm-nm", "--defined-only", "--format=posix", str(obj)], text=True)
            for line in symbols.splitlines():
                name, kind, *_ = line.split()
                if kind.isupper():
                    defined[key].add(name)
                if name.startswith("__export_symbol_"):
                    symbol = name.removeprefix("__export_symbol_")
                    assert symbol not in exports[key]
                    exports[key].add(symbol)
        print("EXPORTS", key, *sorted(exports[key]), flush=True)
        print("EXTERNAL", key, *sorted(imports[key]-defined[key]-{"__this_module"}), flush=True)
    assert sha256(config.read_bytes()).hexdigest() == CONFIG and not list(out.rglob("*.ko"))
    print("No modpost, module packaging, loading, firmware or device access.", flush=True)
    if failed:
        raise SystemExit("object build failed: "+", ".join(failed))
    # The direct and separate layouts are mutually exclusive.
    shared = {"qseecom_start_app", "qseecom_send_command", "qseecom_shutdown_app",
              "qseecom_process_listener_from_smcinvoke"}
    client = {"firmware_request_from_smcinvoke", "get_client_env_object"}
    registration = "provide_qseecom_kernel_fun_ops"
    assert exports["xts"] == client | shared and exports["separate"] == client
    assert exports["proxy"] == shared | {registration}
    assert registration in imports["separate"] and registration not in imports["xts"]
    listener = "qseecom_process_listener_from_smcinvoke"
    assert listener not in imports["si"] and listener in imports["si_proxy"]
    assert exports["si"] == exports["si_proxy"]
    print("PASS proxy-aware SI imports the listener. This checks linkage names only.")
    for layout in (("si", "xts"), ("si_proxy", "separate", "proxy")):
        assert sum(len(exports[n]) for n in layout) == len(set.union(*(exports[n] for n in layout)))
        needed = set.union(*(imports[n]-defined[n] for n in layout))
        needed -= set.union(*(exports[n] for n in layout)) | {"__this_module"}
        print("LAYOUT", layout[1], *sorted(needed), flush=True)
    print("PASS two mutually exclusive symbol layouts. External imports still need ACK providers.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("vendor", "soc", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--kernel", type=Path)
    args = parser.parse_args()
    stage(args.vendor.resolve(), args.soc.resolve(), args.out.resolve())
    if args.kernel:
        compile_objects(args.kernel.resolve(), args.out.resolve())
