#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the patched FastRPC send, wait, callback and prepare paths on host."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

text = (Path(sys.argv[1]) / "drivers/misc/fastrpc.c").read_text()
code = []
for token in ("FASTRPC_LISTENER_HANDLE", "FASTRPC_LISTENER_NEXT2", "FASTRPC_LISTENER_WAKE_MS",
              "FASTRPC_CTXID_MASK", "FASTRPC_CTXID_SEQ_MASK", "FASTRPC_DSP_PD_NOTIFY_CTX", "SENSORS_PD"):
    line, = re.findall(rf"^#define {token}\s+.*$", text, re.M)
    code.append(line)
for fn in ("sensor_next", "invoke_send", "wait_for_response", "rpmsg_callback", "pm_prepare"):
    body, = re.findall(rf"^static [a-z_ ]+ fastrpc_{fn}\([^;{{]*\)\s*\{{.*?^\}}", text, re.M | re.S)
    code.append(body)
assert '.compatible = "xiaomi,houji"' in text
assert re.search(r"domain_id == ADSP_DOMAIN_ID &&\s+of_machine_get_match\(fastrpc_sensor_machines\)", text)
assert ".pm = pm_sleep_ptr(&fastrpc_pm_ops)" in text
assert ".prepare = fastrpc_pm_prepare" in text
assert "return fastrpc_wait_for_response(ctx, kernel);" in text
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp)/"sensor.inc").write_text("\n".join(code)+"\n")
    exe = Path(tmp)/("sensor.exe" if os.name == "nt" else "sensor")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O2", "-Wall",
                    "-Werror", "-UNDEBUG", "-I", tmp, str(Path(__file__).with_name("fastrpc.c")),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
