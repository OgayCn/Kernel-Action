#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run Google PRM sender and reply handler with scripted GPR completions."""
from pathlib import Path
import os
import shlex
import subprocess as sp
import sys
import tempfile

src = (Path(sys.argv[1])/"sound/soc/qcom/qdsp6/q6prm.c").read_text()
assert src.count("param_data->param_id);") == 3
assert "q6prm_reply(prm, data);" in src and "init_completion(&cc->done)" in src
impl = src[src.index("struct q6prm {"):src.index("#define PRM_CMD_REQUEST_HW_RSC")]
impl += src[src.index("static atomic_t prm_sequence"):src.index("static int q6prm_set_hw_core_req")]
impl += src[src.index("static void q6prm_reply("):src.index("static int prm_callback(")]
with tempfile.TemporaryDirectory() as td:
    path = Path(td)/"test.c"
    exe = path.with_suffix(".exe" if os.name == "nt" else "")
    path.write_text(Path(__file__).with_suffix(".c").read_text().replace("/* tested */", impl))
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) +
           ["-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", str(path), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
