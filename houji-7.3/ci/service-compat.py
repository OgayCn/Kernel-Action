#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compare the alternate two-object driver with and without the listener proxy."""
from hashlib import sha256
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

base = runpy.run_path(str(Path(__file__).with_name("service-objects.py")))
parts = ("smcinvoke", "smcinvoke_kernel")
provider = {"qcom_scm_invoke_smc", "qcom_scm_invoke_smc_legacy", "qcom_scm_invoke_callback_response"}
listen = "qseecom_process_listener_from_smcinvoke"
registration = "provide_qseecom_kernel_fun_ops"
api = {"get_client_env_object", "firmware_request_from_smcinvoke"}
extra = {"qseecom_start_app", "qseecom_shutdown_app", "qseecom_send_command", listen}


def stage(vendor, soc, root, proxy):
    src = vendor/base["VENDOR"]
    folder = src/"smcinvoke"
    dest = root/"compat"
    dest.mkdir()
    for name in ("IQSEEComCompat.h", "IQSEEComCompatAppLoader.h"):
        (root/name).write_bytes((folder/name).read_bytes())
    (dest/"trace_smcinvoke.h").write_bytes((folder/"compat/trace_smcinvoke.h").read_bytes())
    hdr = (soc/"include/linux/firmware/qcom/qcom_scm.h").read_text()
    decls = []
    for name in sorted(provider):
        decl, = re.findall(r"^extern int "+name+r"\([^;{}]+\);", hdr, re.M)
        decls.append(decl)
    root_decl = "int get_root_obj(struct Object *rootObj);"
    (dest/"smci-root.h").write_text("struct Object;\n"+root_decl+"\n")
    for part in parts:
        text = (folder/"compat"/(part+".c")).read_text()

        def edit(old, new):
            nonlocal text
            if text.count(old) != 1:
                raise ValueError("review "+part+" "+old)
            text = text.replace(old, new)

        include = '#include "smcinvoke_object.h"'
        edit(include, include+'\n#include "smci-root.h"')
        if part == "smcinvoke":
            tag = "#include <linux/firmware/qcom/qcom_scm.h>"
            edit(tag, tag+"\n"+"\n".join(decls))
            edit("extern "+root_decl+"\n", "")
            edit("&smcinvoke[i], thread_name[i]);", '&smcinvoke[i], "%s", thread_name[i]);')
            edit("\nint smcinvoke_release_filp(", "\nstatic int smcinvoke_release_filp(")
            text = runpy.run_path(str(Path(__file__).with_name("service-compat-fixes.py")))["adjust"](text)
        else:
            for func in ("getObjectFromHandle", "getHandleFromObject"):
                edit("\nint "+func+"(", "\nstatic int "+func+"(")
        (dest/(part+".c")).write_text(text, encoding="utf8", newline="\n")
    flags = ["-I$(src)", "-DSMCINVOKE_TRACE_INCLUDE_PATH=."]
    flags += ["-I"+str(src/q) for q in (".", "linux", "include/linux", "include/uapi",
                                         "include/uapi/linux", "include")]
    flags += ["-I"+str(soc/"include"), "-I"+str(soc/"include/uapi"),
              "-DCONFIG_QTEE_SHM_BRIDGE=1", "-DCONFIG_QCOM_MEM_BUF_DEV_MODULE=1",
              "-DCONFIG_QCOM_SMCINVOKE=1", "-DCONFIG_QSEECOM_COMPAT=1"]
    if proxy:
        flags.append("-DCONFIG_QSEECOM_PROXY_MODULE=1")
    (dest/"Kbuild").write_text("ccflags-y += "+" ".join(flags)+"\nobj-m += smcinvoke_dlkm.o\n"+
                               "smcinvoke_dlkm-y := smcinvoke.o smcinvoke_kernel.o\n")
    return dest


def build(k, vendor, soc, proxy):
    with tempfile.TemporaryDirectory() as folder:
        dest = stage(vendor, soc, Path(folder), proxy)
        goals = [n+".o" for n in parts]
        subprocess.run(["make", "-s", "-k", "-j2", "ARCH=arm64", "LLVM=1", "M="+str(dest), *goals],
                       cwd=k, check=True)
        defined, imports, exports = set(), set(), set()
        mode = "proxy" if proxy else "direct"
        for goal in goals:
            obj = dest/goal
            assert obj.read_bytes()[16:20] == b"\x01\x00\xb7\x00"
            nm = subprocess.check_output(["llvm-nm", "--format=posix", obj], text=True)
            uses = set()
            for line in nm.splitlines():
                name, kind, *_ = line.split()
                if kind == "U":
                    uses.add(name)
                elif kind.isupper():
                    defined.add(name)
                if name.startswith("__export_symbol_"):
                    exports.add(name.removeprefix("__export_symbol_"))
            print("COMPAT_IMPORTS", mode, goal, *sorted(uses), flush=True)
            imports.update(uses)
        need = imports-defined-{"__this_module"}
        assert provider <= need and not list(dest.rglob("*.ko"))
        assert exports == (api if proxy else api | extra)
        assert (listen in need) == (registration in need) == proxy
        assert "kthread_stop_put" in need and "kthread_stop" not in need
        runpy.run_path(str(Path(__file__).with_name("test-service-workers.py")))["test"](
            dest/"smcinvoke.c", proxy)
        if proxy:
            runpy.run_path(str(Path(__file__).with_name("test-service-compat.py")))["test"](dest)
        print("COMPAT_EXPORTS", mode, *sorted(exports))
        print("COMPAT_EXTERNAL", mode, *sorted(need))
        return need


if __name__ == "__main__":
    k, vendor, soc = (Path(p).resolve() for p in sys.argv[1:])
    assert sha256((k/".config").read_bytes()).hexdigest() == base["CONFIG"]
    direct = build(k, vendor, soc, False)
    proxied = build(k, vendor, soc, True)
    assert proxied == direct | {listen, registration}, (proxied-direct, direct-proxied)
    assert sha256((k/".config").read_bytes()).hexdigest() == base["CONFIG"]
    print("PASS compat clients, two separate layouts, no link or device test.")
