#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the four reference ownership objects without installing or loading anything."""
from pathlib import Path
from hashlib import sha256
import runpy
import subprocess
import sys
import tempfile

base = runpy.run_path(str(Path(__file__).with_name("service-objects.py")))
parts = ("mem-buf-dev", "mem-buf-ids", "mem_buf_dma_buf", "mem-buf-dev-gh")
clients = {"mem_buf_current_vmid", "mem_buf_dma_buf_copy_vmperm", "mem_buf_dma_buf_exclusive_owner"}
required = {"gh_rm_mem_accept", "gh_rm_mem_donate", "gh_rm_mem_notify", "gh_rm_mem_release",
            "ghd_rm_mem_lend", "ghd_rm_mem_reclaim", "ghd_rm_mem_share", "hyp_assign_table"}


def stage(soc, out):
    folder = soc/"drivers/soc/qcom/mem_buf"
    for p in [folder/(n+".c") for n in parts] + sorted(folder.glob("*.h")):
        assert p.is_file() and not p.is_symlink()
        text = p.read_text()
        if p.name == "mem-buf-dev.c":
            assert text.count("MODULE_IMPORT_NS(DMA_BUF);") == 1
            text = text.replace("MODULE_IMPORT_NS(DMA_BUF);", 'MODULE_IMPORT_NS("DMA_BUF");')
        if p.name == "trace-mem-buf.h":
            old = "#define TRACE_INCLUDE_PATH ../../../drivers/soc/qcom/mem_buf/"
            assert text.count(old) == 1
            text = text.replace(old, "#define TRACE_INCLUDE_PATH .")
        (out/p.name).write_text(text, encoding="utf8", newline="\n")
    # Use declarations even when the provider is absent in ACK. Inactive
    # header fallbacks must not hide required resource manager operations.
    flags = ["-I$(src)", "-I"+str(soc/"include"), "-I"+str(soc/"include/uapi"),
             "-DCONFIG_QCOM_MEM_BUF_DEV_MODULE=1", "-DCONFIG_QCOM_MEM_BUF_DEV_GH=1",
             "-DCONFIG_GH_RM_DRV_MODULE=1", "-DCONFIG_QCOM_SECURE_BUFFER_MODULE=1"]
    (out/"Kbuild").write_text("ccflags-y += "+" ".join(flags)+"\nobj-m += mem_buf_dev.o\n"+
                              "mem_buf_dev-y := "+" ".join(n+".o" for n in parts)+"\n",
                              encoding="ascii", newline="\n")


def build(k, soc, *, guarded=False, caller=None):
    initial = sha256((k/".config").read_bytes()).hexdigest()
    if not guarded:
        assert initial == base["CONFIG"]
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder)
        stage(soc, out)
        tag = "OWNER"
        if guarded:
            tag = "HELD"
            guard = runpy.run_path(str(Path(__file__).with_name("service-guard.py")))
            guard["owner"](out)
        goals = [n+".o" for n in parts]
        subprocess.run(["make", "-s", "-k", "-j2", "ARCH=arm64", "LLVM=1", "M="+str(out), *goals],
                       cwd=k, check=True)
        defined, imports, exports = set(), set(), set()
        for goal in goals:
            obj = out/goal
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
            print(tag+"_IMPORTS", goal, *sorted(uses), flush=True)
            imports.update(uses)
        need = imports-defined-{"__this_module"}
        assert clients <= exports and required <= need and not list(out.rglob("*.ko"))
        print(tag+"_EXPORTS", *sorted(exports))
        print(tag+"_EXTERNAL", *sorted(need))
        if guarded:
            assert guard["api"] <= exports
            caller(out)
        else:
            print("PASS ownership objects require real RM and assignment providers, no link or device test.")
    assert sha256((k/".config").read_bytes()).hexdigest() == initial


if __name__ == "__main__":
    build(*(Path(p).resolve() for p in sys.argv[1:]))
