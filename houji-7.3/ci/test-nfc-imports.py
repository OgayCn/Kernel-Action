#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect relocatable objects only. Unresolved APIs remain real porting work."""
from pathlib import Path
import runpy
import sys


def symbols(path):
    crcs, providers = {}, {}
    for row in path.read_bytes().splitlines():
        crc, key, provider, *_ = row.split()
        if key in providers:
            raise ValueError(f"{path}: duplicate {key!r}")
        crcs[key] = int(crc, 16)
        providers[key] = provider.decode()
    return crcs, providers


def check(root):
    crcs, providers = symbols(root/"reference/Module.symvers")
    release = (root/"reference/release.txt").read_bytes().strip()
    verify = runpy.run_path(str(Path(__file__).with_name("check-modules.py")))["verify"]
    verify(root/"ipc/qcom_ipc_logging.ko", release, crcs, providers=providers)
    ipc, owners = symbols(root/"ipc/Module.symvers")
    if len(ipc) != 20 or ipc.keys() & crcs.keys() or any(
            Path(owner).name != "qcom_ipc_logging" for owner in owners.values()):
        raise ValueError("unexpected IPC provider or conflicting exports")
    exports = set(map(bytes.decode, crcs))
    available = set(map(bytes.decode, ipc))
    logging = {"ipc_log_context_create", "ipc_log_context_destroy", "ipc_log_string"}
    gaps = {"msm_gpio_mpm_wake_set"}
    for name in ("reference-flags", "state-query"):
        if name == "state-query":
            gaps.add("get_client_env_object")
        # Kbuild generates __this_module during final module linking.
        needs = set((root/name/"imports").read_text().splitlines()) - {"__this_module"}
        print(name, len(needs), "imports; not in Module.symvers", sorted(needs - exports))
        if needs - exports != gaps | logging:
            raise ValueError("review NFC platform dependencies")
        remaining = needs - exports - available
        print(name, "remaining by name after IPC:", sorted(remaining))
        if remaining != gaps:
            raise ValueError("unexpected resolution by IPC module")
        if not {"cdev_add", "device_create"} <= needs or "nci_register_device" in needs:
            raise ValueError("expected a dedicated character device")
        variant = "route-state" if name == "state-query" else "route-reference"
        routed = set((root/variant/"imports").read_text().splitlines()) - {"__this_module"}
        remaining = routed - exports - available
        print(variant, len(routed), "imports; still unresolved:", sorted(remaining))
        if remaining != gaps - {"msm_gpio_mpm_wake_set"}:
            raise ValueError("unexpected routed NFC platform dependency")
        required = logging | {"cdev_add", "device_create", "request_threaded_irq", "free_irq"}
        if not required <= routed or "nci_register_device" in routed:
            raise ValueError("lost char device, IRQ or logging dependency")
    linked = verify(root/"route-reference/houji_nfc_check.ko", release,
                    crcs | ipc, providers=providers | owners)
    if linked.keys() & ipc.keys() != set(map(str.encode, logging)):
        raise ValueError("wrong versioned IPC dependencies")
    print("PASS isolated build only; no device ownership, power or NFC transaction tested")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
