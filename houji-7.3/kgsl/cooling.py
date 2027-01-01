# SPDX-License-Identifier: GPL-2.0-only
"""Validate actual phandles in each raw and renamed Houji GPU tree."""
from struct import pack

MAPS = {f"/thermal-zones/gpuss{i}-thermal/cooling-maps/map0" for i in range(8)}
TRIPS = ((95000, 1000, b"passive\0"), (110000, 1000, b"hot\0"), (115000, 0, b"critical\0"))
GPU = "/soc@0/gpu@3d00000"
KGSL = "/soc@0/qcom,kgsl-3d0@3d00000"


def check(tree, kgsl, renamed=False):
    soc = "/soc" if renamed else "/soc@0"
    handles = {a["phandle"]: p for p, a in tree.items() if "phandle" in a}
    assert len(handles) == sum("phandle" in a for a in tree.values())
    assert all(len(h) == 4 and h not in (bytes(4), b"\xff"*4) for h in handles)

    def active(path):
        while path:
            assert tree[path].get("status", b"okay\0") in (b"okay\0", b"ok\0"), path
            path = path.rsplit("/", 1)[0]

    target = soc + (KGSL if kgsl else GPU).removeprefix("/soc@0")
    active(target)
    assert tree[target]["#cooling-cells"] == pack(">I", 2)
    sensor = soc + "/thermal-sensor@c22a000"
    active(sensor)
    assert tree[sensor]["#thermal-sensor-cells"] == pack(">I", 1)
    if kgsl:
        assert tree[soc + "/gpu@3d00000"]["status"] == b"disabled\0"
    else:
        assert soc + "/qcom,kgsl-3d0@3d00000" not in tree
    assert {n for n in tree if n.startswith("/thermal-zones/gpuss") and
            "/cooling-maps/" in n} == MAPS
    for i in range(8):
        zone = f"/thermal-zones/gpuss{i}-thermal"
        mapped = zone + "/cooling-maps/map0"
        active(mapped)
        assert tree[zone]["polling-delay-passive"] == pack(">I", 10)
        assert tree[zone]["thermal-sensors"] == tree[sensor]["phandle"] + pack(">I", i+1)
        assert tree[mapped]["cooling-device"] == tree[target]["phandle"] + b"\xff"*8, mapped
        assert tree[mapped]["trip"] == tree[zone + "/trips/trip-point0"]["phandle"]
        for j, (temp, hyst, kind) in enumerate(TRIPS):
            trip = zone + f"/trips/trip-point{j}"
            active(trip)
            assert tree[trip]["type"] == kind
            assert tree[trip]["temperature"] == pack(">I", temp)
            assert tree[trip]["hysteresis"] == pack(">I", hyst)
    print("PASS 8 GPU cooling maps and 24 trip points ->", target)
