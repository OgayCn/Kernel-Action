#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise patched Google readiness functions separately from the vendor GPR path."""
import os
from pathlib import Path
import shlex
import subprocess as sp
import sys
import tempfile

src = (Path(sys.argv[1])/"sound/soc/qcom/qdsp6/q6apm.c").read_text()
impl = src[src.index("static DEFINE_MUTEX(apm_service_lock)"):src.index("EXPORT_SYMBOL_GPL(q6apm_is_adsp_ready)")]
probe = src[src.index("static int apm_probe("):src.index("static void apm_remove(")]
remove = src[src.index("static void apm_remove("):].split("\n}", 1)[0]
cb = src[src.index("static int apm_callback("):].split("\n}", 1)[0]
assert probe.index("snd_soc_register_component") < probe.index("of_platform_populate") < probe.index("g_apm = apm")
assert probe.count("&apm_service_lock") == 2 and "if (ret) {" in probe.split("of_platform_populate")[1]
assert remove.index("&apm_service_lock") < remove.index("g_apm = NULL") < remove.index("of_platform_depopulate")
assert cb.count("apm_state_reply(gdev, data)") == 2 and "apm->state" not in cb
assert "case APM_CMD_RSP_GET_SPF_STATE:" not in cb and "apm->result" not in impl
with tempfile.TemporaryDirectory() as td:
    path = Path(td)/"test.c"
    exe = path.with_suffix(".exe" if os.name == "nt" else "")
    path.write_text(Path(__file__).with_suffix(".c").read_text().replace("/* tested */", impl))
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) +
           ["-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", str(path), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
