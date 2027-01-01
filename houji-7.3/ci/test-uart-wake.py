#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the optional GENI RX wake path; no generated device tree leaves CI."""
from copy import deepcopy
from pathlib import Path
import runpy
import struct
import sys

owner = runpy.run_path(str(Path(__file__).with_name("test-uart-map.py")))
parse = owner["cpu"]["parse"]


def cells(blob):
    return [v for v, in struct.iter_unpack(">I", blob)]


def check(base, tree):
    bt = owner["verify"](tree, userspace=True)
    uart = bt.rsplit(b"/", 1)[0]
    root = uart.split(b"/")[1]
    tlmm = b"/"+root+b"/pinctrl@f100000"
    gic = b"/"+root+b"/interrupt-controller@17100000"
    serial = tree[uart]
    assert b"interrupts" not in serial and b"qcom,wakeup-byte" not in serial
    assert tree[gic][b"compatible"].startswith(b"arm,gic-v3\0")
    assert tree[tlmm][b"compatible"].startswith(b"qcom,sm8650-tlmm\0")
    assert cells(tree[gic][b"#interrupt-cells"]) == [4]
    assert cells(tree[tlmm][b"#interrupt-cells"]) == [2]
    assert cells(base[uart][b"interrupts"]) == [0, 461, 4, 0]
    assert cells(serial[b"interrupts-extended"]) == [
        *cells(tree[gic][b"phandle"]), 0, 461, 4, 0, *cells(tree[tlmm][b"phandle"]), 27, 2]
    ranges = cells(tree[tlmm][b"gpio-reserved-ranges"])
    assert len(ranges) % 2 == 0
    assert all(lo + n <= 24 or lo > 27 for lo, n in zip(ranges[::2], ranges[1::2]))
    handles = {cells(v[b"phandle"])[0]: p for p, v in tree.items() if b"phandle" in v}
    assert len(handles) == sum(b"phandle" in v for v in tree.values())
    pdc, = cells(tree[tlmm][b"wakeup-parent"])
    assert b"pdc" in tree[handles[pdc]][b"compatible"]
    assert serial[b"pinctrl-names"] == b"default\0sleep\0"
    active, sleep = [cells(serial[b"pinctrl-%d" % i]) for i in range(2)]
    assert len(active) == len(sleep) == 4 and active[:3] == sleep[:3]
    assert len(set(active + sleep)) == 5
    paths = {handles[h] for h in active + sleep}
    assert set(tree) - set(base) == paths and set(base) <= set(tree)
    for index, handle in enumerate(active + sleep[3:]):
        path = handles[handle]
        assert path.startswith(tlmm+b"/houji-uart-")
        node = tree[path]
        assert node[b"pins"] == b"gpio%d\0" % min(24+index, 27)
        assert node[b"function"] == (b"gpio\0" if index == 4 else b"qup2_se6\0")
        assert cells(node[b"drive-strength"]) == [2]
        bias = [b"disable", b"pull-down", b"pull-up", b"disable", b"pull-down"][index]
        assert set(node) == {b"pins", b"function", b"phandle", b"drive-strength", b"bias-"+bias}
    # Phandles may be renumbered when the compiler adds the five pin groups.
    # Check PMU enable ownership by resolving the provider, not by raw ID.
    for dt in (base, tree):
        for pin, key in ((16, b"wlan-enable-gpios"), (17, b"bt-enable-gpios")):
            assert cells(dt[b"/wcn7850-pmu"][key]) == [*cells(dt[tlmm][b"phandle"]), pin, 0]
    changed = {b"interrupts", b"interrupts-extended", b"pinctrl-names", b"pinctrl-0", b"pinctrl-1"}
    for prop in set(base[uart]) | set(serial):
        if prop not in changed:
            assert prop in base[uart] and prop in serial
            if prop in (b"status", b"compatible", b"reg", b"clock-names", b"interconnect-names"):
                assert base[uart][prop] == serial[prop]


def main(before, after):
    base, first = parse(before.read_bytes())
    tree, second = parse(after.read_bytes())
    assert first == second
    check(base, tree)
    u = tree[b"/aliases"][b"serial0"].rstrip(b"\0")
    for prop in (b"interrupts-extended", b"pinctrl-1", b"pinctrl-names"):
        bad = deepcopy(tree)
        bad[u][prop] = {b"interrupts-extended": tree[u][prop][:-4]+struct.pack(">I", 4),
                        b"pinctrl-1": tree[u][b"pinctrl-0"], b"pinctrl-names": b"default\0"}[prop]
        try:
            check(base, bad)
        except AssertionError:
            continue
        raise ValueError("failed to catch a wake configuration change")
    print("PASS UART 461, dedicated RX wake GPIO27 falling edge, active/sleep mux and 3 negatives")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
