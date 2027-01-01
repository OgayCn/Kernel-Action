#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Copy only the checked GPU zones and trips onto inert virt endpoints."""
from pathlib import Path
import runpy
import subprocess as sp

base = Path(__file__).resolve().parents[1]
read = runpy.run_path(str(base.parent/"houji-7.3-sde/dts/n3-rgb.py"))["read"]
audit = runpy.run_path(str(base/"kgsl/cooling.py"))["check"]


def add_cooling(dst, board):
    tree, _ = read(board)
    audit(tree, True)
    assert sp.check_output(["fdtget", dst, "/", "compatible"]).strip() == b"linux,dummy-virt"
    root = sp.check_output(["fdtget", "-l", dst, "/"]).split()
    assert b"thermal-zones" not in root and not any(n.startswith(b"houji-df-") for n in root)
    text = ["""/dts-v1/;
/plugin/;
&{/} {
    sensor: houji-df-sensor { #thermal-sensor-cells = <1>; };
    gpu: houji-df-cooler { #cooling-cells = <2>; };
    houji-df-inactive { #cooling-cells = <2>; status = "disabled"; };
    thermal-zones {"""]
    for i in range(8):
        name = f"gpuss{i}-thermal"
        n = "/thermal-zones/" + name
        sensor = int.from_bytes(tree[n]["thermal-sensors"][4:], "big")
        delay = int.from_bytes(tree[n]["polling-delay-passive"], "big")
        limits = tree[n + "/cooling-maps/map0"]["cooling-device"][4:]
        assert limits == b"\xff"*8
        text.append(f"""{name} {{
            polling-delay-passive = <{delay}>;
            thermal-sensors = <&sensor {sensor}>;
            cooling-maps {{ map0 {{
                trip = <&alert{i}>;
                cooling-device = <&gpu 0xffffffff 0xffffffff>;
            }}; }};
            trips {{""")
        for j in range(3):
            p = tree[n + f"/trips/trip-point{j}"]
            label = f"alert{i}: " if not j else ""
            kind = p["type"][:-1].decode("ascii")
            temp = int.from_bytes(p["temperature"], "big")
            hyst = int.from_bytes(p["hysteresis"], "big")
            text.append(f"""{label}trip-point{j} {{
                temperature = <{temp}>; hysteresis = <{hyst}>; type = "{kind}";
            }};""")
        text.append("}; };")
    text.append("}; };")
    overlay = dst.with_suffix(".dtbo")
    sp.run(["dtc", "-I", "dts", "-O", "dtb", "-o", overlay],
           input="\n".join(text).encode(), check=True)
    tmp = dst.with_suffix(".thermal")
    sp.run(["fdtoverlay", "-i", dst, "-o", tmp, overlay], check=True)
    tmp.replace(dst)
