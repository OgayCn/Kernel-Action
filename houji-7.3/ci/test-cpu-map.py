#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compare the upstream CPU map with the houji map or check compiled board DTBs."""
from pathlib import Path
import runpy
import sys

fdt = runpy.run_path(str(Path(__file__).with_name("rename-nodes.py")))
MAP = b"/cpus/cpu-map"
FREQ = [0, 0, 3, 3, 3, 1, 1, 2]
SIZES = [2, 3, 2, 1]


def partition(tree, sizes):
    expected = {MAP: {}}
    domains = set()
    idx = 0
    for cluster, count in enumerate(sizes):
        parent = MAP + b"/cluster%d" % cluster
        expected[parent] = {}
        for core in range(count):
            cpu = tree[b"/cpus/cpu@%x" % (idx * 256)]
            assert cpu.get(b"status", b"okay\0") == b"okay\0"
            assert int.from_bytes(cpu[b"reg"], "big") == idx * 256
            handle = cpu[b"phandle"]
            assert len(handle) == 4 and int.from_bytes(handle, "big") > 0
            expected[parent + b"/core%d" % core] = {b"cpu": handle}
            freq = cpu[b"qcom,freq-domain"]
            assert len(freq) == 8 and int.from_bytes(freq[4:], "big") == FREQ[idx]
            domains.add(freq[:4])
            idx += 1
    assert idx == 8 and len(domains) == 1
    assert len({x[b"cpu"] for x in expected.values() if x}) == 8
    subset = {p:v for p,v in tree.items() if p == MAP or p.startswith(MAP+b"/")}
    assert subset == expected, "unexpected CPU hierarchy"
    return {p:v for p,v in tree.items() if p not in subset}


def parse(blob):
    tree = fdt["props"](blob, {})
    counts = [t for t, _, _ in fdt["tokens"](blob)]
    assert counts.count(1) == len(tree) and counts.count(3) == sum(map(len, tree.values()))
    return tree, blob[int.from_bytes(blob[16:20], "big"):int.from_bytes(blob[8:12], "big")]


def compare(before, after):
    orig, r1 = parse(before)
    new, r2 = parse(after)
    assert r1 == r2
    a, b = partition(orig, [8]), partition(new, SIZES)
    assert a == b, [k for k in a.keys() | b.keys() if a.get(k) != b.get(k)][:8]
    print("PASS 2+3+2+1, frequency domains 0/3/1/2, reserved table and", len(a), "other nodes unchanged")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--required"]:
        assert len(sys.argv) >= 3
        for arg in sys.argv[2:]:
            path = Path(arg)
            tree = parse(path.read_bytes())[0]
            partition(tree, SIZES)
            pool = tree[b"/reserved-memory/houji-display"]
            assert pool[b"compatible"] == b"shared-dma-pool\0" and pool[b"reusable"] == b""
            assert pool[b"size"] == (164 << 20).to_bytes(8, "big")
            assert pool[b"alignment"] == (4 << 20).to_bytes(8, "big")
            assert pool[b"alloc-ranges"] == (2**32 - 1).to_bytes(16, "big")
            assert not {b"linux,cma-default", b"no-map", b"reg", b"status"} & pool.keys()
            print(path.name, "PASS reusable display CMA 164 MiB below 4 GiB")
            print(path.name, "PASS 2+3+2+1 and 0/3/1/2 frequency domains")
    else:
        assert len(sys.argv) == 3
        compare(*(Path(n).read_bytes() for n in sys.argv[1:]))
