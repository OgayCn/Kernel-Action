#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Link transport providers in a disposable tree only. Do not install or load."""
import os
from pathlib import Path
import runpy
import subprocess as sp
import sys

here = Path(__file__).resolve().parent
tee = runpy.run_path(str(here/"tee-compile.py"))
pool = runpy.run_path(str(here/"service-pool.py"))
verify = runpy.run_path(str(here/"check-modules.py"))["verify"]
hooks = {"gunyah_rm_register_platform_ops", "gunyah_rm_unregister_platform_ops", "qcom_scm_assign_mem"}
external = {"qtee_shmbridge_allocate_shm", "qtee_shmbridge_free_shm", "provide_qseecom_kernel_fun_ops",
            "qseecom_start_app", "qseecom_shutdown_app", "qseecom_send_command",
            "qseecom_process_listener_from_smcinvoke"}
missing = {"qcom_scm_assign_mem_notifier_register", "qcom_scm_assign_mem_regions"}


def stage(k, soc, dest):
    for name, data in pool["edits"](k).items():
        (k/name).write_bytes(data)
    dest.mkdir()
    (dest/"service-pool.c").write_bytes((here/"service-pool.c").read_bytes())
    (dest/"qseecom_proxy.c").write_bytes((soc/"drivers/misc/qseecom_proxy.c").read_bytes())
    (dest/"Kbuild").write_text(
        f"ccflags-y += -I{soc}/include -I{soc}/include/uapi\n"
        "CFLAGS_service-pool.o += -DCONFIG_QTEE_SHM_BRIDGE=1\n"
        "CFLAGS_qseecom_proxy.o += -DCONFIG_QSEECOM_PROXY_MODULE=1\n"
        "obj-m += service-pool.o qseecom_proxy.o\n")


def check(k, dest):
    tee["inspect"]()
    sp.run(["make", "-s", "-j2", "ARCH=arm64", "LLVM=1", "M="+str(dest), "modules"], check=True)
    versions, providers = {}, {}
    for root in (k, dest):
        added = set()
        for row in (root/"Module.symvers").read_bytes().splitlines():
            crc, name, provider, *_ = row.split()
            assert name not in versions, name
            versions[name] = int(crc, 16)
            providers[name] = provider.decode()
            added.add(name.decode())
        if root == dest:
            assert added == external, added
    release = (k/"include/config/kernel.release").read_bytes().strip()
    assert release.startswith(b"7.3.6-android18-houji")
    assert not missing & {name.decode() for name in versions}
    assert providers[b"qcom_tzmem_bridge_active"] == "vmlinux"
    for mod in (k/"drivers/virt/gunyah/gunyah_qcom.ko", k/"drivers/tee/tee.ko",
                k/"drivers/tee/qcomtee/qcomtee.ko", k/"drivers/firmware/qcom/qcom_pas_tee.ko",
                dest/"service-pool.ko", dest/"qseecom_proxy.ko"):
        table = verify(mod, release, versions, providers=providers)
        names = {key.decode() for key in table}
        if mod.name == "gunyah_qcom.ko":
            assert hooks <= names and all(providers[n.encode()] == "vmlinux" for n in hooks)
        if mod.name == "service-pool.ko":
            assert {"qcom_tzmem_bridge_active", "qcom_tzmem_pool_new", "qcom_tzmem_alloc",
                    "qcom_tzmem_pool_free", "qcom_tzmem_free", "qcom_tzmem_to_phys"} <= names
        if mod.name == "qseecom_proxy.ko":
            assert not names & external
    print("PASS six linked modules, both CRC tables, provider dependencies, no hardware or firmware calls.")
    print("Missing SCM operations:", *sorted(missing))


if __name__ == "__main__":
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    k, dest = temp/"k", temp/"external"
    assert os.environ["GITHUB_ACTIONS"] == "true" and k == Path.cwd()
    before = temp/"board.config"
    if sys.argv[1] == "stage":
        assert (k/".config").read_bytes() == before.read_bytes()
        stage(k, temp/"soc", dest)
    else:
        tee["wanted"]["GUNYAH_QCOM_PLATFORM"] = "m"
        tee["config"](tee["load"](before), tee["load"](k/".config"))
        if sys.argv[1] == "check":
            check(k, dest)
        else:
            assert sys.argv[1] == "config"
