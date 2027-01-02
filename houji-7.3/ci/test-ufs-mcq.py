#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the pinned QCOM MCQ geometry predicate with the actual register constants."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

host = Path(sys.argv[1])/"drivers/ufs/host"
src = (host/"ufs-qcom.c").read_text()
hdr = (host/"ufs-qcom.h").read_text()
begin = src.index("static bool ufs_qcom_houji_mcq_valid(")
end = src.index("static int ufs_qcom_mcq_config_resource(", begin)
body = src[end:src.index("static int ufs_qcom_op_runtime_config(", end)]
assert body.index('of_machine_is_compatible("xiaomi,houji")') < body.index("ufs_qcom_houji_mcq_valid(")
assert body.index("return -EINVAL;") < body.index("devm_ioremap_resource(")
assert "hba->mcq_capabilities" in body and "hba->nr_hw_queues" in body
macros = src[src.index("#define MCQ_QCFGPTR_MASK"):src.index("#define MCQ_QCFG_SIZE")]
for name in ("MCQCAP_QCFGPTR", "MCQ_CONFIG_OFFSET", "MCQ_SQD_OFFSET", "MCQ_STRIDE"):
    line, = re.findall(r"^#define UFS_QCOM_"+name+r"\s+.*$", hdr, re.M)
    macros += line+"\n"
test = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <assert.h>
#ifdef NDEBUG
#error assertions required
#endif
typedef uint64_t u64;
typedef uint32_t u32;
#define GENMASK(h,l) 0xffU
""" + macros + src[begin:end] + r"""
#define valid ufs_qcom_houji_mcq_valid
int main(void)
{
    unsigned int n = 0;
    for (unsigned int ptr = 0; ptr < 256; ptr++)
        for (unsigned int max = 1; max <= 256; max++)
            for (unsigned int q = 0; q <= 33; q++) {
                u32 cap = 0xa500ff00U | (ptr << 16) | (max - 1);
                bool ok = ptr == 224 && q && q <= 32 && q <= max;
                assert(valid(0x1d84000, 0x3000, 0x1da0000, 0x7000, cap, q) == ok);
                n++;
            }
    u64 r[] = {0x1d84000, 0x3000, 0x1da0000, 0x7000};
    for (unsigned int i = 0; i < 4; ++i)
        for (unsigned int b = 0; b < 64; ++b) {
            r[i] ^= UINT64_C(1) << b;
            assert(!valid(r[0], r[1], r[2], r[3], 0xe0001f, 9));
            r[i] ^= UINT64_C(1) << b;
        }
    printf("PASS Houji MCQ geometry: %u capability cases and 256 altered resources\n", n);
}
"""
with tempfile.TemporaryDirectory() as td:
    path = Path(td)/"mcq.c"
    path.write_text(test)
    binary = path.with_suffix(".exe" if os.name == "nt" else "")
    subprocess.run(shlex.split(os.environ.get("HOSTCC", "cc")) + [
        "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", str(path), "-o", str(binary)], check=True)
    subprocess.run([binary], check=True)
