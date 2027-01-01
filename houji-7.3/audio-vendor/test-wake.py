#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the controller's actual per-line arbitration logic without MMIO."""
from pathlib import Path
import os
import shlex
import subprocess as sp
import sys
import tempfile

source = (Path(sys.argv[1]) / "drivers/pinctrl/qcom/pinctrl-msm.c").read_text()
assert source.count("houji_swr_vote(") == 4
test = """
#undef NDEBUG
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stdint.h>
typedef uint32_t u32;
typedef uint8_t u8;
#define BIT(n) (1U << (n))
""" + source[source.index("#define HOUJI_SWR_VOTE"):source.index("static DEFINE_MUTEX(houji_swr_lock)")]
test += source[source.index("static int houji_swr_index"):source.index("static void houji_swr_detach")]
test += """
int main(void)
{
    const u32 mask = BIT(7);

    for (unsigned pin = 0; pin < 300; pin++)
        assert(houji_swr_index(pin) == (pin == 166 ? 0 : pin == 169 ? 1 : -EINVAL));
    for (unsigned n = 0; n < 65536; n++) {
        u8 votes = 0;
        u32 cfg = (0x53360040 | (n << 8)) & ~mask;
        bool irq = false, swr = false;

        for (unsigned step = 0; step < 8; step++) {
            unsigned op = (n >> (step * 2)) & 3;
            u32 old = cfg;
            if (op < 2)
                swr = op & 1;
            else
                irq = op & 1;
            cfg = houji_swr_vote(&votes, op < 2 ? HOUJI_SWR_VOTE : HOUJI_IRQ_VOTE,
                                 op & 1, cfg, mask);
            assert(!((cfg ^ old) & ~mask));
            assert(!!(cfg & mask) == (swr || irq));
        }
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "wake.c"
    path.write_text(test)
    exe = path.with_suffix(".exe" if os.name == "nt" else "")
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) + [
        "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", str(path), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
print("PASS 65536 IRQ/SoundWire sequences and 300 pin indices (no MMIO)")
