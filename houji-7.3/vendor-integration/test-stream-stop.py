#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Execute the patched NGD stop and SLIMbus teardown bodies with a recording transport."""
from pathlib import Path
import os
import re
import shlex
import subprocess
import sys
import tempfile


def body(data, signature):
    name = signature.split("(")[0].split()[-1]
    unique(data, name)
    i = data.index("\n"+signature)+1
    return data[i:data.index("\n}", i)+2]+"\n"


def unique(data, name):
    # Include different return types. A complete object build also runs in CI.
    definitions = re.findall(r"^(?:static\s+)?\w+[ \t]+" + re.escape(name) +
                             r"\s*\([^;{}]*\)\s*\{", data, re.M)
    if len(definitions) != 1:
        raise ValueError(f"expected one definition of {name}, saw {len(definitions)}")


def main(root):
    ngd = (root/"drivers/slimbus/qcom-ngd-ctrl.c").read_text()
    stream = (root/"drivers/slimbus/stream.c").read_text()
    assert "ctrl->ctrl.disable_stream = qcom_slim_ngd_disable_stream;" in ngd
    assert "mutex_init(&ctrl->stream_lock);" in ngd
    unique(ngd, "qcom_slim_ngd_remove")
    unique(ngd, "qcom_slim_ngd_activate")
    assert ".remove = qcom_slim_ngd_remove," in ngd
    functions = "".join(body(ngd, "static int qcom_slim_ngd_"+name+"(")
                        for name in ("remove_channels", "change", "enable_stream", "disable_stream"))
    functions += "".join(body(stream, "int slim_stream_"+name+"(")
                         for name in ("disable", "unprepare_disconnect_port", "unprepare"))
    compile_test("test-stream-stop.c", "/* DRIVER BODIES */", functions)
    compile_test("test-prepare.c", "/* DRIVER BODY */", body(stream, "int slim_stream_prepare("))


def compile_test(name, marker, code):
    with tempfile.TemporaryDirectory() as tmp:
        test = Path(tmp)/"test.c"
        fixture = Path(__file__).with_name(name).read_text()
        assert fixture.count(marker) == 1
        test.write_text(fixture.replace(marker, code))
        exe = Path(tmp)/("check.exe" if os.name == "nt" else "check")
        subprocess.run([*shlex.split(os.environ.get("HOSTCC", "cc")), "-O1", "-std=gnu11",
                        "-Wall", "-Wextra", "-Werror", test, "-o", exe], check=True)
        subprocess.run([exe], timeout=20, check=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
    src = (Path(sys.argv[2])/"techpacks-conn/src/bt-kernel/slimbus/btfm_slim.c").read_text()
    for name in ("btfm_close_ports", "btfm_slim_enable_ch", "btfm_slim_disable_ch"):
        unique(src, name)
    code = src[src.index("static DEFINE_MUTEX(btfm_stream_lock);"):src.index("static int btfm_slim_alloc_port(")]
    ids = sorted(set(re.findall(r"\bQCA_\w+", code)))
    compile_test("test-bt-stream.c", "/* CHANNEL BODIES */", "enum {"+",".join(ids)+"};\n"+code)
