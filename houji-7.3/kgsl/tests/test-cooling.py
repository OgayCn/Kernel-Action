#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Same-size errors must fail even when the rest of the compiled DTB is intact."""
from pathlib import Path
import runpy
import sys

base = Path(__file__).resolve().parents[1]
read = runpy.run_path(str(base.parents[1]/"houji-7.3-sde/dts/n3-rgb.py"))["read"]
cooling = runpy.run_path(str(base/"cooling.py"))
tree, _ = read(Path(sys.argv[1]))
check = cooling["check"]
check(tree, True)
count = 0


def reject(node, key, value):
    global count
    changed = {**tree, node: {**tree[node], key: value}}
    try:
        check(changed, True)
    except AssertionError:
        count += 1
        return
    raise AssertionError(f"accepted {node} {key}")


for i in range(8):
    z = f"/thermal-zones/gpuss{i}-thermal"
    m = z + "/cooling-maps/map0"
    reject(m, "cooling-device", tree[cooling["GPU"]]["phandle"] + b"\xff"*8)
    reject(m, "cooling-device", tree[m]["cooling-device"][:-4] + bytes(4))
    reject(m, "trip", tree[f"/thermal-zones/gpuss{(i+1)%8}-thermal/trips/trip-point0"]["phandle"])
    reject(z, "thermal-sensors", tree[z]["thermal-sensors"][:4] + bytes(4))
    reject(z, "polling-delay-passive", bytes(4))
    for j in range(3):
        trip = z + f"/trips/trip-point{j}"
        for key in ("temperature", "hysteresis"):
            reject(trip, key, (1).to_bytes(4, "big"))
reject(cooling["KGSL"], "status", b"disabled\0")
reject(cooling["KGSL"], "#cooling-cells", bytes(4))
assert count == 90
print(f"PASS {count} rejected GPU thermal mutations")
