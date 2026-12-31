#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the houji TouchComm parser and IRQ handler against synthetic SPI and MT."""
from pathlib import Path
import os
import re
import shlex
import subprocess
import sys
import tempfile

src = Path(sys.argv[1]) / "drivers/input/touchscreen/houji_tcm.c"
source = src.read_text(encoding="utf-8")


def extract(pattern):
    found = list(re.finditer(pattern, source, re.S | re.M))
    if len(found) != 1:
        raise ValueError(f"expected one {pattern} in {src}, found {len(found)}")
    m = found[0]
    return f'#line {source.count(chr(10), 0, m.start()) + 1} "{src.name}"\n{m[0]}\n'


descriptor = extract(r"^static const u8 houji_tcm_format\[\] = \{.*?^\};")
cfg = bytes(int(x.strip(), 0) for x in descriptor.split("{", 1)[1].split("}")[0].split(",") if x.strip())
if (list(cfg[:22:2]) != [16, 27, 22, 30, 18, 32, 33, 34, 35, 37, 24] or
        list(cfg[1:22:2]) != [8, 48, 4, 4, 16, 16, 16, 4, 4, 16, 8] or
        cfg[22] != 1 or list(cfg[23:-2:2]) != list(range(6, 13)) or
        list(cfg[24:-2:2]) != [4, 4, 16, 16, 16, 8, 8] or cfg[-2:] != b"\x03\x00"):
    raise ValueError("stock report descriptor changed, recheck the fixture")
print(f"Descriptor {len(cfg)} bytes, header {sum(cfg[1:22:2])} bits, object {sum(cfg[24:-2:2])} bits",
      flush=True)
for expected in (r"input_mt_init_slots\(t->input, t->max_objects, INPUT_MT_DIRECT \| INPUT_MT_DROP_UNUSED\)",
                 r"houji_tcm_command\(t, 0x05, &houji_touch_report, 1, &len\)"):
    if re.search(expected, source) is None:
        raise ValueError(f"setup assumption changed: {expected}")

counts = extract(r"^struct houji_tcm_counts \{.*?^\};")
code = descriptor + extract(r"^static const u8 houji_touch_report = .*?;")
for fn in ("message", "command", "configure", "report", "count_input", "irq", "counts_show"):
    code += extract(rf"^static (?:int|irqreturn_t|void) houji_tcm_{fn}\([^;{{]*\)\s*\{{.*?^\}}")

with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "counts.inc").write_text(counts, encoding="utf-8")
    (Path(tmp) / "report.inc").write_text(code, encoding="utf-8")
    exe = Path(tmp) / ("report.exe" if os.name == "nt" else "report")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1", "-Wall",
                    "-Werror", "-UNDEBUG", "-I", tmp, str(Path(__file__).with_name("touch-report.c")),
                    "-o", str(exe)], check=True)
    for args in ([], ["short"], ["partial"]):
        subprocess.run([str(exe), *args], check=True, timeout=10)
