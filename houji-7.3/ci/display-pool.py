#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Append just the Houji display pool to an otherwise unchanged virt DTB."""
from pathlib import Path
import runpy
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
parse = runpy.run_path(str(HERE/"test-cpu-map.py"))["parse"]


def prepare(src, out):
    tree, _ = parse(src.read_bytes())
    if tree[b""][b"compatible"] != b"linux,dummy-virt\0":
        raise ValueError("expected QEMU virt")
    body = (HERE.parent/"dts/houji-display-pool.dtsi").read_text()
    dts = out.with_suffix(".dts")
    dtbo = out.with_suffix(".dtbo")
    dts.write_text("""/dts-v1/;
/plugin/;
/ {
    fragment@0 {
        target-path = "/";
        __overlay__ {
            #address-cells = <2>;
            #size-cells = <2>;
            reserved-memory {
                #address-cells = <2>;
                #size-cells = <2>;
                ranges;
""" + body + """
            };
        };
    };
};
""", encoding="ascii")
    sp.run(["dtc", "-I", "dts", "-O", "dtb", "-o", dtbo, dts], check=True)
    sp.run(["fdtoverlay", "-i", src, "-o", out, dtbo], check=True)
    edited, _ = parse(out.read_bytes())
    pool = b"/reserved-memory/houji-display"
    if pool in tree or pool not in edited or any(edited[n] != p for n, p in tree.items()):
        raise ValueError("unexpected virt device change")
    if edited.keys() - tree.keys() - {b"/reserved-memory", pool}:
        raise ValueError("unexpected nodes")


if __name__ == "__main__":
    prepare(*map(Path, sys.argv[1:]))
