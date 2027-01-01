#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check object dependencies only. No module linking, loading or power operations."""
from pathlib import Path
import subprocess
import sys

CLIENT = {"btpower_register_slimdev", "btpower_get_chipset_version"}
PLATFORM = {"get_client_env_object"}


def names(objects, mode):
    found = set()
    for path in objects:
        lines = subprocess.check_output(["llvm-nm", "--extern-only", mode, str(path)], text=True)
        found.update(row.split()[-1] for row in lines.splitlines() if row.strip())
    return found


def check(need, provided, kernel):
    # __this_module is provided by Kbuild at module link time.
    external = need - provided - {"__this_module"}
    missing = external - kernel
    return external, missing


def verify(base, exports):
    power = [base/"power/btpower.o"]
    audio = [base/"bt"/(leaf+".o") for leaf in ("btfm_slim", "btfm_slim_slave", "btfm_slim_codec")]
    kernel = {line.split()[1] for line in exports.read_text().splitlines()}
    need, defined = "--undefined-only", "--defined-only"
    pdefs = names(power, defined)
    p_external, p_missing = check(names(power, need), pdefs, kernel)
    a_external, a_missing = check(names(audio, need), names(audio, defined), kernel)
    print("btpower external", len(p_external), "not in kernel exports", sorted(p_missing))
    print("bt_fm_slim external", len(a_external), "not in kernel exports", sorted(a_missing))
    if "houji_radio_set_wake" not in p_external or "msm_gpio_mpm_wake_set" in p_external:
        raise ValueError("review SW_CTRL wake provider")
    if p_missing != PLATFORM or not PLATFORM.isdisjoint(pdefs):
        raise ValueError("review power wake and secure-state dependencies")
    if a_missing != CLIENT or not CLIENT <= pdefs:
        raise ValueError("review Bluetooth audio dependencies")
    if not {"slim_stream_free", "slim_stream_unprepare_disconnect_port"} <= a_external:
        raise ValueError("missing stream cleanup")
    print("PASS object references only; device power, secure state and codec NOT ready")


if __name__ == "__main__":
    verify(*map(Path, sys.argv[1:]))
