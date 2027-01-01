#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Verify a real proxy and report the still unlinked client object's providers."""
from pathlib import Path
import runpy
import sys

PROXY = {"provide_qseecom_kernel_fun_ops", "qseecom_start_app", "qseecom_shutdown_app",
         "qseecom_send_command", "qseecom_process_listener_from_smcinvoke"}
SHARED = {"qtee_shmbridge_" + s for s in ("allocate_shm", "deregister", "flush_shm_buf",
          "free_shm", "inv_shm_buf", "is_enabled", "register")}
SCM = {"qcom_scm_invoke_" + s for s in ("callback_response", "smc", "smc_legacy")}
MEM = {"mem_buf_dma_buf_copy_vmperm", "mem_buf_dma_buf_exclusive_owner"}
CLIENT = {"get_client_env_object", "firmware_request_from_smcinvoke"}


def audit(exports, proxy, definitions, needs, nfc):
    if proxy != PROXY or (proxy | CLIENT) & exports:
        raise ValueError("duplicate or changed provider")
    if {s.removeprefix("__export_symbol_") for s in definitions
            if s.startswith("__export_symbol_")} != CLIENT or not CLIENT <= definitions:
        raise ValueError("review client exports")
    if nfc & CLIENT != {"get_client_env_object"}:
        raise ValueError("expected a hardware query consumer")
    if needs & proxy != {"provide_qseecom_kernel_fun_ops", "qseecom_process_listener_from_smcinvoke"}:
        raise ValueError("review proxy registration")
    gaps = needs - exports - proxy - {"__this_module"}
    if gaps != SHARED | SCM | MEM:
        raise ValueError(f"review service dependencies: {sorted(gaps)}")
    return gaps


def check(root):
    symbols = runpy.run_path(str(Path(__file__).with_name("test-nfc-imports.py")))["symbols"]
    verify = runpy.run_path(str(Path(__file__).with_name("check-modules.py")))["verify"]
    crcs, owners = symbols(root/"reference/Module.symvers")
    release = (root/"reference/release.txt").read_bytes().strip()
    verify(root/"proxy/qseecom_proxy.ko", release, crcs, providers=owners)
    proxy, providers = symbols(root/"proxy/Module.symvers")
    if any(Path(owner).name != "qseecom_proxy" for owner in providers.values()):
        raise ValueError("wrong proxy provider")

    def names(rel):
        return set((root/rel).read_text().splitlines())

    imports = names("client/imports")
    print("proxy dependencies", sorted(imports & PROXY))
    print("Public compat listener implementation returns -EOPNOTSUPP. Not functional coverage.")
    missing = audit(set(map(bytes.decode, crcs)), set(map(bytes.decode, proxy)),
                    names("client/definitions"), imports, names("route-state/imports"))
    print("client object imports", len(imports - {"__this_module"}),
          "still missing by name", len(missing), sorted(missing))
    print("Build-only. Client cannot link. No module load or firmware transaction.")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
