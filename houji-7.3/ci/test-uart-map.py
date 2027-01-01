#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compare the optional OS4 UART variant against the kernel-owned board."""
from copy import deepcopy
import hashlib
from pathlib import Path
import runpy
import sys

cpu = runpy.run_path(str(Path(__file__).with_name("test-cpu-map.py")))


def verify(tree, *, userspace):
    uart = tree[b"/aliases"][b"serial0"].removesuffix(b"\0")
    assert uart in (b"/soc/geniqup@8c0000/serial@898000", b"/soc@0/geniqup@8c0000/serial@898000")
    assert tree[uart][b"compatible"] == b"qcom,geni-uart\0"
    assert tree[uart][b"status"] == b"okay\0" and tree[uart][b"pinctrl-0"]
    assert tree[uart.rsplit(b"/", 1)[0]].get(b"status", b"okay\0") == b"okay\0"
    chosen = tree.get(b"/chosen", {})
    assert not any(k in chosen for k in (b"stdout-path", b"linux,stdout-path"))
    assert b"console=ttyHS0" not in chosen.get(b"bootargs", b"")
    bt = uart+b"/bluetooth"
    assert tree[bt][b"compatible"] == b"qcom,wcn7850-bt\0"
    assert tree[bt].get(b"status") == (b"disabled\0" if userspace else None)
    children = {n for n, row in tree.items() if n.rpartition(b"/")[0] == uart and
                row.get(b"status", b"okay\0") in (b"okay\0", b"ok\0") and b"compatible" in row}
    assert children == (set() if userspace else {bt})
    pmu = tree[b"/wcn7850-pmu"]
    assert pmu[b"compatible"] == b"qcom,wcn7850-pmu\0"
    assert pmu.get(b"status", b"okay\0") == b"okay\0"
    assert pmu[b"bt-enable-gpios"] != pmu[b"wlan-enable-gpios"]
    assert sum(k.endswith(b"-supply") for k in tree[bt]) == 7
    assert sum(k.endswith(b"-supply") for k in pmu) == 7
    cpu["partition"](tree, cpu["SIZES"])
    return bt


def compare(before, after):
    base, reserved = cpu["parse"](before)
    alt, reserved_alt = cpu["parse"](after)
    bt = verify(base, userspace=False)
    assert verify(alt, userspace=True) == bt
    assert reserved == reserved_alt
    base[bt][b"status"] = b"disabled\0"
    assert base == alt, [path for path in base.keys() | alt.keys() if base.get(path) != alt.get(path)][:5]
    # Match the guest test's host-side selector independently of DT property order.
    digest = hashlib.sha256(reserved)
    for node, props in sorted(alt.items()):
        for field in (node, *(key for pair in sorted(props.items()) for key in pair)):
            digest.update(len(field).to_bytes(4, "big"))
            digest.update(field)
        digest.update(b"\xff"*4)
    print("tty tree content", digest.hexdigest())
    print("PASS serial0 free of serdev children, sole change WCN7850 child status; PMU, Wi-Fi and CPU map unchanged")


def reject_conflicts(after):
    alt = cpu["parse"](after)[0]
    uart = alt[b"/aliases"][b"serial0"].rstrip(b"\0")
    for case in ("disabled-uart", "second-client", "power", "console", "alias"):
        test = deepcopy(alt)
        if case == "disabled-uart":
            test[uart][b"status"] = b"disabled\0"
        elif case == "second-client":
            test[uart+b"/other"] = {b"compatible": b"test,client\0"}
        elif case == "power":
            pmu = test[b"/wcn7850-pmu"]
            pmu[b"bt-enable-gpios"] = pmu[b"wlan-enable-gpios"]
        elif case == "console":
            test.setdefault(b"/chosen", {})[b"stdout-path"] = b"serial0\0"
        else:
            test[b"/aliases"][b"serial0"] = b"/other\0"
        try:
            verify(test, userspace=True)
        except AssertionError:
            continue
        raise ValueError(f"missed UART conflict: {case}")
    print("PASS rejected 5 UART conflicts")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("expected kernel-owned and tty DTBs")
    compare(*(Path(n).read_bytes() for n in sys.argv[1:]))
    reject_conflicts(Path(sys.argv[2]).read_bytes())
