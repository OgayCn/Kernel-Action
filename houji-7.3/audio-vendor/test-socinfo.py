#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host-test the exact machine driver's bounds checks with Google's wire layout."""
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import sys
import tempfile

kernel, vendor = map(Path, sys.argv[1:])
soc = (kernel / "include/linux/soc/qcom/socinfo.h").read_text()
src = (vendor / "techpacks-conn/src/audio-kernel/asoc/pineapple.c").read_text()
assert src.count("pineapple_display_disabled(") == 2
body = src[src.index("static int pineapple_display_disabled"):src.index("static int pineapple_check_display")]
assert "return pineapple_display_disabled(data, size);" in src
assert "dev_err_probe(&pdev->dev, PTR_ERR(card)" in src
head = re.sub(r"^#include <linux/types.h>$", "", soc, flags=re.M)
test = r"""
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32, __le32;
#define offsetofend(t, m) (offsetof(t, m) + sizeof(((t *)0)->m))
static u32 get_unaligned_le32(const u8 *p)
{
    return p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24;
}
""" + head + "\n" + body + r"""
static void put(u8 *p, u32 x)
{
    for (int i = 0; i < 4; i++)
        p[i] = x >> (8 * i);
}
int main(void)
{
    const size_t count = offsetof(struct socinfo, num_subset_parts);
    const size_t off = offsetof(struct socinfo, nsubset_parts_array_offset);
    const size_t start = sizeof(struct socinfo);
    const size_t size = start + 5 * 4;
    u8 buf[sizeof(struct socinfo) + 21] = {0};
    u8 *p = buf + 1;
    put(p, 22);
    put(p + count, 5);
    put(p + off, start);
    put(p + start + 12, 1);
    for (size_t len = 0; len < size; len++)
        assert(pineapple_display_disabled(p, len) == -EINVAL);
    for (u32 n = 0; n < 256; n++) {
        put(p + start + 16, 0xffff0000U | n);
        assert(pineapple_display_disabled(p, size) == (int)(n & 1));
    }
    put(p, 13);
    assert(pineapple_display_disabled(p, size) == -EOPNOTSUPP);
    put(p, 0x1000e);
    assert(pineapple_display_disabled(p, size) == -EOPNOTSUPP);
    put(p, 14);
    assert(pineapple_display_disabled(p, size) == 1);
    u32 counts[] = {0, 4, 6, 0x40000005U, UINT32_MAX};
    for (size_t i = 0; i < 5; i++) {
        put(p + count, counts[i]);
        assert(pineapple_display_disabled(p, size) == -EINVAL);
    }
    put(p + count, 5);
    u32 offsets[] = {0, off, start + 1, size, size + 1, UINT32_MAX};
    for (size_t i = 0; i < 6; i++) {
        put(p + off, offsets[i]);
        assert(pineapple_display_disabled(p, size) == -EINVAL);
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp) / "table.c"
    source.write_text(test)
    exe = source.with_suffix(".exe" if os.name == "nt" else "")
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) + [
        "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
print("PASS SMEM display part, truncation, adjacent entries, flags, versions and bounds")
