#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check an isolated upstream QCOMTEE build. No hardware or firmware calls."""
from pathlib import Path
import runpy
import subprocess
import sys

load = runpy.run_path(str(Path(__file__).with_name("check-config.py")))["load"]
wanted = {"TEE": "m", "QCOMTEE": "m", "QCOM_TZMEM_MODE_GENERIC": "n",
          "QCOM_TZMEM_MODE_SHMBRIDGE": "y", "TEE_DMABUF_HEAPS": "y"}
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
    require(after["CONFIG_QCOM_QSEECOM"] == "n", "QSEECOM changed")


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
    for name in ("tee", "qcomtee/qcomtee"):
        mod = "drivers/tee/"+name+".ko"
        record = subprocess.check_output(["modinfo", mod], text=True)
        require("7.3.6-android18-houji" in record, "kernel release")
        if name == "tee":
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
