#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the pinned ADC5 Gen3 firmware channel lookup over the compiled inputs."""
import os
from pathlib import Path
import re
import runpy
import shlex
import subprocess as sp
import sys
import tempfile

kernel, dtb = map(Path, sys.argv[1:])
pmic = runpy.run_path(str(Path(__file__).with_name("test-pmic.py")))
tree = pmic["props"](dtb.read_bytes(), {})
bus = b"/soc@0/spmi@c400000"
pmic["validate"](tree, bus)
inputs = [int.from_bytes(a[b"reg"], "big") for path, a in tree.items()
          if path.startswith(bus + b"/pmic@0/adc@9000/channel@")]
assert inputs[:9] == list(pmic["original"]) and len(set(inputs)) == len(inputs) == 16
driver = (kernel/"drivers/iio/adc/qcom-spmi-adc5-gen3.c").read_text()
header = (kernel/"include/linux/iio/adc/qcom-adc5-gen3-common.h").read_text()
translate, = re.findall(r"^static int adc5_gen3_fwnode_xlate\(.*?^}", driver, re.M | re.S)
macros, = re.findall(r"^#define ADC5_GEN3_VIRTUAL_SID_MASK.*?^#define ADC5_GEN3_V_CHAN.*?\n[^\n]+", header, re.M | re.S)
table = driver.split("adc5_gen3_chans_pmic[ADC5_MAX_CHANNEL] = {", 1)[1].split("};", 1)[0]
codes = dict(re.findall(r"^#define\s+(ADC5_GEN3_\w+)\s+(0x[0-9a-fA-F]+)\b", header, re.M))
available = {int(codes[name], 16) for name in re.findall(r"\[(ADC5_GEN3_\w+)\]", table)}
assert all(reg & 255 in available for reg in inputs)
assert "sid = FIELD_GET(ADC5_GEN3_VIRTUAL_SID_MASK, chan);" in driver
assert "chan = FIELD_GET(ADC5_GEN3_CHANNEL_MASK, chan);" in driver
source = r"""
#include <errno.h>
#include <assert.h>
#include <stdio.h>
#define GENMASK(h,l) (((1U << ((h)+1)) - 1) & ~((1U << (l))-1))
#define FIELD_PREP(m,v) (((v) << __builtin_ctz(m)) & (m))
#define FIELD_GET(m,v) (((v) & (m)) >> __builtin_ctz(m))
struct fwnode_reference_args { int args[1]; };
struct adc5_chip {
    int nchannels;
    struct { struct { unsigned channel, sid; } common_props; } chan_props[16];
};
struct iio_dev { struct adc5_chip chip; };
#define iio_priv(d) (&(d)->chip)
""" + macros + "\n" + translate + "\nstatic const int ids[] = {" + ", ".join(map(str, inputs)) + r"""};
int main(void)
{
    struct iio_dev dev = { .chip.nchannels = 16 };
    for (int i = 0; i < 16; ++i) {
        dev.chip.chan_props[i].common_props.sid = FIELD_GET(ADC5_GEN3_VIRTUAL_SID_MASK, ids[i]);
        dev.chip.chan_props[i].common_props.channel = FIELD_GET(ADC5_GEN3_CHANNEL_MASK, ids[i]);
    }
    for (int id = 0; id <= 65535; id++) {
        struct fwnode_reference_args ref = { .args = { id } };
        int expected = -ENOENT;
        for (int i = 0; i < 16; i++)
            if (id == ids[i]) expected = i;
        assert(adc5_gen3_fwnode_xlate(&dev, &ref) == expected);
    }
    puts("PASS ADC5 Gen3 lookup: 16 channels, 65520 absent, original nine indices intact");
}
"""
with tempfile.TemporaryDirectory() as temp:
    src = Path(temp)/"test.c"
    exe = src.with_suffix(".exe" if os.name == "nt" else "")
    src.write_text(source)
    sp.run([*shlex.split(os.environ.get("HOSTCC", "cc")), "-O2", "-UNDEBUG", "-Wall",
            "-Wextra", "-Werror", src, "-o", exe], check=True, timeout=120)
    sp.run([exe], check=True, timeout=10)
