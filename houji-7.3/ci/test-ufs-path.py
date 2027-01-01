#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Review the N3 platform path for Android's boot_devices lookup after renaming."""
from pathlib import Path
import runpy
import struct
import sys

cpu = runpy.run_path(str(Path(__file__).with_name("test-cpu-map.py")))
BOOT = b"soc/1d84000.ufshc"
HOST = b"/soc/ufshc@1d84000"


def cells(blob):
    return [v for v, in struct.iter_unpack(">I", blob)]


def active(tree, path):
    while path:
        assert tree[path].get(b"status", b"okay\0") in (b"okay\0", b"ok\0")
        path = path.rpartition(b"/")[0]


def verify(tree):
    # Restricted to this simple-bus layout. Google drivers/of/device.c
    # keeps kbasename for the addressless bus and uses %llx.%pOFn for the child.
    path, = [p for p, n in tree.items() if b"qcom,sm8650-ufshc" in n.get(b"compatible", b"").split(b"\0")]
    root, _, leaf = path.rpartition(b"/")
    active(tree, path)
    bus, u = tree[root], tree[path]
    assert b"reg" not in bus and bus[b"compatible"] == b"simple-bus\0"
    assert cells(tree[b""][b"#address-cells"]) == [2]
    assert cells(bus[b"#address-cells"]) == cells(bus[b"#size-cells"]) == [2]
    assert cells(bus[b"ranges"]) == [0, 0, 0, 0, 16, 0] and b"mask" not in u
    assert cells(u[b"reg"]) == [0, 0x1d84000, 0, 0x3000]
    addr = int.from_bytes(u[b"reg"][:8], "big")
    assert root[1:] + b"/%x." % addr + leaf.partition(b"@")[0] == BOOT
    assert path == HOST and b"/soc@0" not in tree
    assert cells(u[b"lanes-per-direction"]) == [2]
    assert cells(u[b"interrupts"]) == [0, 265, 4, 0]
    handles = {n[b"phandle"]: p for p, n in tree.items() if b"phandle" in n}
    assert len(handles) == sum(b"phandle" in n for n in tree.values())

    def ref(data):
        assert len(data) == 4 and data in handles
        name = handles[data]
        active(tree, name)
        return tree[name]

    def require(key, names, args):
        data = u[key]
        assert len(data) == 4 * sum(1 + len(row) for row in args)
        assert len(names) == len(args)
        for name, row in zip(names, args):
            provider = ref(data[:4])
            assert provider[b"compatible"].split(b"\0")[0] == b"qcom," + name
            assert cells(data[4:4+len(row)*4]) == row
            data = data[4+len(row)*4:]

    gcc = b"sm8650-gcc"
    require(b"phys", [b"sm8650-qmp-ufs-phy"], [[]])
    require(b"qcom,ice", [b"sm8650-inline-crypto-engine"], [[]])
    require(b"iommus", [b"sm8650-smmu-500"], [[96, 0]])
    require(b"power-domains", [gcc], [[4]])
    require(b"resets", [gcc], [[25]])
    require(b"reset-gpios", [b"sm8650-tlmm"], [[210, 1]])
    require(b"clocks", [gcc]*4 + [b"sm8650-tcsr"] + [gcc]*3,
            [[155], [1], [154], [170], [3], [168], [164], [166]])
    assert u[b"clock-names"].split(b"\0") == [
        b"core_clk", b"bus_aggr_clk", b"iface_clk", b"core_clk_unipro", b"ref_clk",
        b"tx_lane0_sync_clk", b"rx_lane0_sync_clk", b"rx_lane1_sync_clk", b""]
    require(b"interconnects", [b"sm8650-aggre1-noc", b"sm8650-mc-virt", b"sm8650-gem-noc",
                               b"sm8650-config-noc"], [[4, 7], [1, 7], [3, 3], [37, 3]])
    assert u[b"interconnect-names"] == b"ufs-ddr\0cpu-ufs\0"
    assert ref(u[b"vcc-supply"])[b"regulator-name"] == b"vreg_l17b\0"
    assert ref(u[b"vccq-supply"])[b"regulator-name"] == b"vreg_l1c\0"
    ref(u[b"required-opps"])


def main(file):
    tree, _ = cpu["parse"](file.read_bytes())
    verify(tree)
    u = tree[HOST]
    for key, val in [(b"status", b"disabled\0"), (b"phys", u[b"qcom,ice"]),
                     (b"clocks", u[b"clocks"][:-8]), (b"vccq-supply", u[b"vcc-supply"]),
                     (b"reg", bytes(16))]:
        try:
            verify({**tree, HOST: {**u, key: val}})
        except AssertionError:
            continue
        raise ValueError(f"undetected change to {key}")
    for old, new in [(b"/soc/", b"/soc@0/"), (b"/ufshc@", b"/ufs@")]:
        try:
            verify({(p+b"/").replace(old, new, 1)[:-1]: v for p, v in tree.items()})
        except AssertionError:
            continue
        raise ValueError(f"undetected rename to {new}")
    print("PASS UFS soc/1d84000.ufshc, providers, 7 negatives")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
