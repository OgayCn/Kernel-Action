#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the N3 PM callbacks with the real 7.3 bulk rollback functions."""
import os
from pathlib import Path
import shlex
import subprocess as sp
import sys
import tempfile

root = Path(sys.argv[1])
folder = root/"drivers/pinctrl/qcom"
common = (folder/"pinctrl-lpass-lpi.c").read_text()
header = (folder/"pinctrl-lpass-lpi.h").read_text()
soc = (folder/"pinctrl-sm8650-lpass-lpi.c").read_text()
bulk = (root/"drivers/clk/clk-bulk.c").read_text()
clk = (root/"include/linux/clk.h").read_text()


def function(txt, start):
    i = txt.index(start)
    return txt[i:txt.index("\n}", i)+2]+"\n"


assert common.count("pm_runtime_resume_and_get(") == 1 and common.count("lpi_access_get(") == 5
assert common.index("lpi_setup_clocks(pctrl)") < common.index("devm_pm_runtime_enable(dev)")
for name in ("lpi_gpio_read", "lpi_gpio_set_mux", "lpi_config_set_slew_rate", "lpi_config_set"):
    code = function(common, "static int "+name+"(")
    access = code.index("lpi_access_get(")
    fail = code.index("if (ret < 0)\n\t\treturn ret;", access)
    end = code.index("pm_runtime_put_autosuspend(")
    ops = [code.index(key) for key in ("lpi_gpio_read_reg(", "lpi_gpio_write_reg(", "ioread32(", "iowrite32(")
           if key in code]
    assert ops and access < fail < min(ops) <= max(ops) < end
assert "RUNTIME_PM_OPS(sm8650_lpi_suspend, sm8650_lpi_resume, NULL)" in soc
impl = "".join(function(bulk, sig) for sig in (
    "void clk_bulk_unprepare(", "int __must_check clk_bulk_prepare(",
    "void clk_bulk_disable(", "int __must_check clk_bulk_enable("))
impl += "static inline int "+function(clk, "\nclk_bulk_prepare_enable(")
impl += function(clk, "static inline void clk_bulk_disable_unprepare(")
impl += function(header, "static inline void lpi_drop_votes(")
impl += function(common, "static int lpi_setup_clocks(")
impl += function(soc, "static int sm8650_lpi_resume(")
impl += function(soc, "static int sm8650_lpi_suspend(")
impl += function(common, "static int lpi_access_get(")
impl += function(common, "static int lpi_gpio_read(")
with tempfile.TemporaryDirectory() as td:
    path = Path(td)/"test.c"
    exe = path.with_suffix(".exe" if os.name == "nt" else "")
    path.write_text(Path(__file__).with_suffix(".c").read_text().replace("/* tested */", impl))
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) +
           ["-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", str(path), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
