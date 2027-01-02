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


def family(k, soc, source, root, vendor):
    rm, span, owner = [root/d for d in ("pine", "span", "owner")]
    for directory in (rm, span, owner):
        directory.mkdir()
    runpy.run_path(str(here/"service-pineapple.py"))["stage"](k, source, rm)
    bridge = runpy.run_path(str(here/"transport-owner.py"))
    bridge["replies"](rm)
    bridge["stage"](k, soc, rm, owner)
    runpy.run_path(str(here/"test-service-pineapple.py"))["test"](rm)
    runpy.run_path(str(here/"test-transport-owner.py"))["test"](rm, owner)
    runpy.run_path(str(here/"service-rm.py"))["stage"](k, soc, span)
    for step in ("service-batches", "service-span"):
        runpy.run_path(str(here/(step+".py")))["stage"](span)
    runpy.run_path(str(here/"test-service-span.py"))["test"](span)
    flags = (span/"Kbuild").read_text().splitlines()[0]
    (span/"Kbuild").write_text(flags+"\nobj-m += secure_buffer.o\n")
    caller = runpy.run_path(str(here/"service-n3.py"))["stage"](vendor, soc, root)
    runpy.run_path(str(here/"service-binding.py"))["stage"](caller)
    guard = runpy.run_path(str(here/"service-guard.py"))
    guard["caller"](caller)
    guard["change"](caller/"Kbuild", [("ccflags-y += ", f"ccflags-y += -I{rm}/include -I{k} ")])
    runpy.run_path(str(here/"test-service-binding.py"))["test"](caller/"smcinvoke.c", owner)
    (root/"Kbuild").write_text("obj-m += pine/ span/ owner/ compat/\n")


def verify_family(k, root, release, versions, providers):
    sp.run(["make", "-s", "-j2", "ARCH=arm64", "LLVM=1", "M="+str(root),
            "KBUILD_EXTRA_SYMBOLS="+str(root.parent/"external/Module.symvers"), "modules"], cwd=k, check=True)
    apis = {}
    for row in (root/"Module.symvers").read_bytes().splitlines():
        crc, name, provider, *_ = row.split()
        assert name not in versions, name
        versions[name] = int(crc, 16)
        providers[name] = provider.decode()
        apis.setdefault(Path(provider.decode()).name, set()).add(name.decode())
    expected = {"gh_arm_drv": 5, "gh_rm_drv": 61, "gh_msgq": 7, "gh_dbl": 10,
                "secure_buffer": 5, "mem_buf_dev": 79, "smcinvoke_dlkm": 2}
    assert {tag: len(api) for tag, api in apis.items()} == expected, apis.keys()
    deps = {"gh_rm_drv": {"gh_arm_drv", "gh_dbl", "gh_msgq"},
            "mem_buf_dev": {"gh_rm_drv", "secure_buffer"},
            "smcinvoke_dlkm": {"mem_buf_dev", "service-pool", "qseecom_proxy"}}
    modules = sorted(root.rglob("*.ko"))
    assert len(modules) == 7 and {m.stem for m in modules} == set(expected)
    for mod in modules:
        table = verify(mod, release, versions, providers=providers)
        names = {key.decode() for key in table}
        uses = {Path(providers[key]).name for key in table} & (set(expected) | {"service-pool", "qseecom_proxy"})
        assert uses == deps.get(mod.stem, set()), (mod.name, uses)
        assert not names & missing
        if mod.stem == "mem_buf_dev":
            owner = runpy.run_path(str(here/"service-owner.py"))
            assert names & (apis["gh_rm_drv"] | apis["secure_buffer"]) == owner["required"]
            assert owner["clients"] | {"mem_buf_bridge_hold", "mem_buf_bridge_drop"} <= apis[mod.stem]
        if mod.stem == "gh_rm_drv":
            assert {"gunyah_rm_call", "gunyah_rm_notifier_register", "gunyah_rm_notifier_unregister"} <= names
        if mod.stem == "secure_buffer":
            assert {"qcom_scm_assign_mem", "qcom_scm_is_available"} <= names
        if mod.stem == "smcinvoke_dlkm":
            assert apis[mod.stem] == {"firmware_request_from_smcinvoke", "get_client_env_object"}
            assert {"qcom_scm_qtee_invoke_smc", "qcom_scm_qtee_callback_response", "mem_buf_bridge_hold",
                    "mem_buf_bridge_drop", "mem_buf_dma_buf_exclusive_owner", "mem_buf_dma_buf_copy_vmperm",
                    "qtee_shmbridge_allocate_shm", "qtee_shmbridge_free_shm", "provide_qseecom_kernel_fun_ops",
                    "qcom_tzmem_shm_bridge_create", "qcom_scm_shm_bridge_delete"} <= names
            assert not {"qcom_scm_invoke_smc_legacy", "qseecom_process_listener_from_smcinvoke"} & names
    print("PASS seven more linked modules, shared Pineapple declarations, one-span provider and N3 caller.")
    print("Listener and device operation remain untested. No modules installed or loaded.")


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
    verify_family(k, dest.parent/"family", release, versions, providers)


if __name__ == "__main__":
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    k, dest = temp/"k", temp/"external"
    assert os.environ["GITHUB_ACTIONS"] == "true" and k == Path.cwd()
    before = temp/"board.config"
    if sys.argv[1] == "stage":
        assert (k/".config").read_bytes() == before.read_bytes()
        stage(k, temp/"soc", dest)
        root = temp/"family"
        root.mkdir()
        family(k, temp/"soc", temp/"pineapple", root, temp/"vendor")
    else:
        tee["wanted"]["GUNYAH_QCOM_PLATFORM"] = "m"
        tee["config"](tee["load"](before), tee["load"](k/".config"))
        if sys.argv[1] == "check":
            check(k, dest)
        else:
            assert sys.argv[1] == "config"
