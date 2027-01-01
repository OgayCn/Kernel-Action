#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect relocatable objects only. Unresolved APIs remain real porting work."""
from pathlib import Path
import sys


def check(root):
    exports = {row.split()[1] for row in (root/"reference/Module.symvers").read_text().splitlines()}
    gaps = {"msm_gpio_mpm_wake_set", "ipc_log_context_create", "ipc_log_context_destroy", "ipc_log_string"}
    for name in ("reference-flags", "state-query"):
        if name == "state-query":
            gaps.add("get_client_env_object")
        # Kbuild generates __this_module during final module linking.
        needs = set((root/name/"imports").read_text().splitlines()) - {"__this_module"}
        print(name, len(needs), "imports; not in Module.symvers", sorted(needs - exports))
        if needs - exports != gaps:
            raise ValueError("review NFC platform dependencies")
        if not {"cdev_add", "device_create"} <= needs or "nci_register_device" in needs:
            raise ValueError("expected a dedicated character device")
    print("PASS objects only; no device ownership, power or NFC transaction tested")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
