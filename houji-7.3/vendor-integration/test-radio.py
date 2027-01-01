#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the patched functions with a simulated DT and register bank."""
from pathlib import Path
import os
import shlex
import subprocess as sp
import sys
import tempfile

here = Path(__file__).resolve().parent
src = (Path(sys.argv[1]) / "drivers/pinctrl/qcom/pinctrl-msm.c").read_text()
bt = (Path(sys.argv[2]) / "techpacks-conn/src/bt-kernel/pwr/btpower.c").read_text()
assert src.count("houji_radio_vote(") == 4
assert src.count("houji_radio_vote(&pctrl->radio_votes[d->hwirq - 18]") == 2
assert "msm_gpio_mpm_wake_set" not in bt
assert bt.count("rc = houji_bt_wake(pwr_data, rc);") == 2
assert bt.count("houji_radio_set_wake(&pdev->dev, 18, false)") == 1
for fn in ("bt_regulators_pwr", "platform_regulators_pwr"):
    code = bt.split("static int " + fn + "(", 1)[1].split("\n}", 1)[0]
    assert code.index("perisec_cnss_bt_hw_disable_check(") < code.index("houji_bt_wake(") < code.index("vreg_enable(")
impl = src[src.index("#define HOUJI_BT_VOTE"):src.index("EXPORT_SYMBOL_GPL(houji_radio_set_wake)")]
impl += bt[bt.index("static int houji_bt_wake("):bt.index("static int bt_regulators_pwr(")]
with tempfile.TemporaryDirectory() as td:
    file = Path(td)/"test.c"
    exe = file.with_suffix(".exe" if os.name == "nt" else "")
    file.write_text((here/"test-radio.c").read_text().replace("/* functions */", impl))
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) +
           ["-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", str(file), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
