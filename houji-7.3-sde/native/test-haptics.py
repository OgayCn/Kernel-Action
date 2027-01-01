#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check exported OF aliases in both the installed module and depmod index."""
from pathlib import Path
import runpy
import sys

here = Path(__file__).resolve().parent
stage = runpy.run_path(str(here/"first-stage.py"))
read_tree = runpy.run_path(str(here.parent/"dts/n3-rgb.py"))["read"]


def check(build, modules):
    rel = (build/"release.txt").read_text().strip()
    base = modules/"lib/modules"/rel
    tree, _ = read_tree(build/"ci-only/native-rgb.dtb")
    paths = [p for p, props in tree.items()
             if b"qcom,hv-haptics" in props.get("compatible", b"").split(b"\0")]
    if len(paths) != 1:
        raise ValueError("expected one N3 haptics controller")
    path, = paths
    while path:
        if tree[path].get("status", b"okay\0") not in (b"okay\0", b"ok\0"):
            raise ValueError("disabled N3 haptics controller or parent")
        path = path.rsplit("/",1)[0]
    f, = (base/"kernel").rglob("qcom-hv-haptics.ko")
    sec = stage["check"]["sections"](f.read_bytes())
    aliases = {s[6:].decode() for s in sec[b".modinfo"].split(b"\0") if s.startswith(b"alias=")}
    lines = (base/"modules.alias").read_text().splitlines()
    for tag in ("hv-haptics","pm8350b-haptics","pm5100-haptics"):
        for suffix in ("","C*"):
            key = "of:N*T*Cqcom," + tag + suffix
            matches = [s.split()[-1] for s in lines if s.startswith("alias "+key+" ")]
            if key not in aliases or matches != ["qcom_hv_haptics"]:
                raise ValueError("missing or ambiguous alias "+key)
    print("PASS active N3 haptics node, 6 OF aliases inside ELF and modules.alias")


if __name__ == "__main__":
    check(*map(Path,sys.argv[1:]))
