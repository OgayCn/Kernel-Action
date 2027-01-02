#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Use the patched source, including the actual target callback, in an isolated virt test."""
from pathlib import Path
import re
import shutil
import sys

here = Path(__file__).resolve().parent
src, out = map(Path, sys.argv[1:])
out.mkdir(exist_ok=True)
scale = (src/"kgsl_pwrscale.c").read_text()
ctrl = (src/"kgsl_pwrctrl.c").read_text()
dt = (here.parents[1]/"dts/sm8650-xiaomi-houji-kgsl.dts").read_text(encoding="utf8")
rates = re.findall(r"qcom,gpu-pwrlevel@(\d+) \{ reg = <(\d+)>; qcom,gpu-freq = <(\d+)>;", dt)
assert rates == [(str(i), str(i), str(mhz*1000000))
                 for i, mhz in enumerate([680, 629, 578, 500, 422, 366, 310, 231])]
assert "qcom,initial-pwrlevel = <7>;" in dt and 'qcom,adreno-gpu-gen7-9-1' in dt
gpu = (src/"adreno-gpulist.h").read_text().split("adreno_gpu_core_gen7_9_1 = {", 1)[1].split("\n};", 1)[0]
assert "ADRENO_GMU_BASED_DCVS" not in gpu and "gen7_9_0_hwsched_gpudev" in gpu
assert "if (!ADRENO_FEATURE(adreno_dev, ADRENO_GMU_BASED_DCVS))\n\t\tdevice->host_based_dcvs = true;" in (src/"adreno.c").read_text()
assert "device->pwrscale.devfreq_enabled = true;" in (src/"adreno_gen7_hwsched.c").read_text()
assert "devfreq->data = gpu_profile->private_data;" in (src/"governor_msm_adreno_tz.c").read_text()
assert "gpu_profile->private_data = &adreno_tz_data;" in scale
assert re.search(r"devfreq_add_device\(&pdev->dev, &gpu_profile->profile,\s+governor, NULL\);", scale)


def extract(text, *names):
    for name in names:
        f, = re.findall(rf"^static [^\n(]*\b{name}\([^;{{]*?\)\n\{{.*?^\}}", text, re.M | re.S)
        yield f + "\n"


(out/"levels.inc").write_text("static unsigned long rates[] = {" +
                              ", ".join(row[2] for row in rates) + "};\n" +
                              "".join(extract(ctrl, "_adjust_pwrlevel", "kgsl_qos_cap")))
(out/"targets.inc").write_text("".join(extract(scale, "kgsl_devfreq_target", "kgsl_devfreq_get_cur_freq")) +
                               "".join(extract(ctrl, "pmqos_max_notifier_call",
                                               "kgsl_cooling_get_max_state", "kgsl_cooling_get_cur_state",
                                               "kgsl_cooling_set_cur_state", "kgsl_set_thermal_constraint")))
shutil.copyfile(here/"cooling-guest.h", out/"cooling-guest.h")
shutil.copyfile(here/"devfreq-guest.c", out/"houji_df_test.c")
(out/"Kbuild").write_text("obj-m := houji_df_test.o\n")
print("PASS host DCVS, extended profile and eight board rates")
