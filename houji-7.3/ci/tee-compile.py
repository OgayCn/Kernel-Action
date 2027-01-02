#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check an isolated upstream QCOMTEE build. No hardware or firmware calls."""
from pathlib import Path
import runpy
import subprocess
import sys

load = runpy.run_path(str(Path(__file__).with_name("check-config.py")))["load"]
# PAS_TEE defaults to m on ARCH_QCOM and matches OP-TEE, not QCOMTEE.
# The static pool is a hidden default under TEE_DMABUF_HEAPS and HAS_IOMEM.
wanted = {"TEE": "m", "QCOMTEE": "m", "QCOM_TZMEM_MODE_GENERIC": "n",
          "QCOM_TZMEM_MODE_SHMBRIDGE": "y", "TEE_DMABUF_HEAPS": "y",
          "OPTEE_STATIC_PROTMEM_POOL": "y", "QCOM_PAS_TEE": "m"}
needed = {"qcom_scm_qtee_invoke_smc", "qcom_scm_qtee_callback_response",
          "qcom_tzmem_shm_bridge_create", "qcom_tzmem_shm_bridge_delete", "tee_device_register"}


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def config(before, after):
    delta = {k.removeprefix("CONFIG_"): after.get(k, "n") for k in before.keys() | after.keys()
             if before.get(k, "n") != after.get(k, "n")}
    print("Effective changes", sorted(delta.items()))
    require(before.get("CONFIG_QCOM_TZMEM_MODE_GENERIC") == "y" and before.get("CONFIG_TEE") == "n",
            "unexpected board baseline")
    require(delta == wanted, "review effective configuration changes")
    for k in ("QCOM_SCM", "QCOM_TZMEM", "RUST", "ANDROID_BINDER_IPC_RUST", "MODULES", "MODVERSIONS"):
        require(after["CONFIG_"+k] == "y", k)
    require(after["CONFIG_QCOM_QSEECOM"] == "n" and after.get("CONFIG_OPTEE", "n") == "n",
            "unexpected secondary driver")
    require(after["CONFIG_QCOM_PAS"] == "y", "PAS core changed")


def symbols(exports, imports):
    require(needed <= imports, "missing QCOMTEE references: "+str(sorted(needed-imports)))
    missing = imports - exports.keys()
    require(not missing, "unresolved references: "+str(sorted(missing)))
    for name in sorted(needed):
        provider = "drivers/tee/tee" if name == "tee_device_register" else "vmlinux"
        require(exports[name] == provider, "wrong provider for "+name)
        print(name, provider)


def inspect():
    exports = {}
    for row in Path("Module.symvers").read_text().splitlines():
        _, name, provider, *_ = row.split()
        require(name not in exports, "duplicate "+name)
        exports[name] = provider
    for mod in ("drivers/tee/tee.ko", "drivers/firmware/qcom/qcom_pas_tee.ko",
                "drivers/tee/qcomtee/qcomtee.ko"):
        record = subprocess.check_output(["modinfo", mod], text=True)
        require("7.3.6-android18-houji" in record, "kernel release")
        if mod == "drivers/tee/tee.ko":
            continue
        if mod.endswith("/qcom_pas_tee.ko"):
            raw = subprocess.check_output(["llvm-nm", "--undefined-only", mod], text=True)
            require("tee_client_open_context" in raw and "tee_client_invoke_func" in raw, "PAS imports")
            print("PASS separate PAS TEE client built. This client matches OP-TEE only.")
            continue
        aliases = subprocess.check_output(["modinfo", "-F", "alias", mod], text=True).splitlines()
        require("platform:qcomtee" in aliases, "missing platform alias")
        raw = subprocess.check_output(["llvm-nm", "--undefined-only", mod], text=True)
        imports = {line.split()[1] for line in raw.splitlines() if line.split()[:1] == ["U"]}
        symbols(exports, imports)
        print("PASS", len(imports), "strong imports and platform alias. No OS4 ABI or device test.")


if __name__ == "__main__":
    config(load(Path(sys.argv[1])), load(Path(".config")))
    if len(sys.argv) == 3 and sys.argv[2] == "--linked":
        inspect()
