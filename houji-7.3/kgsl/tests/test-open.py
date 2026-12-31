#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the pinned KGSL open functions before and after the local patch."""
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import tempfile

import sys
import shutil
root = Path(__file__).resolve().parent


def functions(text):
    parts=[]
    for name in ("kgsl_get_minor", "kgsl_close_device", "kgsl_open_device", "kgsl_open"):
        item, = re.findall(rf"^static [^\n(]*\b{name}\([^;{{]*?\)\n\{{.*?^\}}", text, re.M|re.S)
        parts.append(item)
    # Same publication, with all sysfs / registration work omitted.
    publish=text.split("static int _register_device(struct kgsl_device *device)",1)[1]
    publish=publish.split("mutex_lock(&kgsl_driver.devlock);",1)[1].split("mutex_unlock(&kgsl_driver.devlock);",1)[0]
    parts.append("static int publish(struct kgsl_device *device) { int minor; mutex_lock(&kgsl_driver.devlock);"
                 +publish+"mutex_unlock(&kgsl_driver.devlock); return minor; }")
    return "\n".join(parts)+"\n"


def build(directory, observed):
    src=functions((directory/"kgsl.c").read_text(encoding="utf8"))
    if observed:
        assert all(word not in src for word in ("current->", "houji_step(", "houji_result(", "%d", "%s"))
        assert src.count('pr_info("HOUJI-KGSL: ') == 4
        header=(directory/"kgsl_device.h").read_text(encoding="utf8")
        members=re.findall(r"^\s*bool houji_(?:bringup|client)_seen;.*$",header,re.M)
        assert len(members)==2
        (directory/"seen.inc").write_text("\n".join(members)+"\n",encoding="utf8")
    (directory/"functions.inc").write_text(src,encoding="utf8")
    exe=directory/("test.exe" if os.name=="nt" else "test")
    cc=shlex.split(os.environ.get("HOSTCC","cc"))
    sp.run([*cc,"-std=gnu11","-O2","-UNDEBUG","-Wall","-Wextra","-Werror",
            *(["-DOBSERVED"] if observed else []),"-I",str(directory),str(root/"open.c"),"-o",str(exe)],
           check=True,timeout=180)
    signature=sp.check_output([str(exe)],timeout=10)
    assert signature.splitlines()[-1] == b"PASS: KGSL private replay"
    return signature


source = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as td:
    copy = Path(td)
    for name in ("kgsl.c", "kgsl_device.h"):
        shutil.copyfile(source/name, copy/name)
    new = build(copy, True)
    patch, = (root.parent/"patches").glob("0012-*.patch")
    sp.run(["git", "apply", "--reverse", "--whitespace=nowarn", str(patch)], cwd=copy, check=True)
    assert new == build(copy, False)
    print("PASS: order, rc, PM, allocation, rollback, lock scope, retries, interleaving, per-instance tags")
