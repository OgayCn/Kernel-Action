#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the Houji DT checks with a synthetic property reader, without touching DSPs."""
import os
from pathlib import Path
import shlex
import subprocess as sp
import sys
import tempfile

root = Path(sys.argv[1]) / "techpacks-conn/src/audio-kernel"
driver = (root / "ipc/gpr-lite.c").read_text()
body = driver[driver.index("static int houji_gpr_service"):driver.index("static int gpr_remove_device")]
assert '.compatible = "qcom,gpr"' not in driver
assert driver.index("houji_gpr_validate(dev->of_node)") < driver.index("gpr_priv = gpr;")
model = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <bindings/qcom,gpr.h>
typedef uint32_t u32;
struct device_node {
	u32 reg;
	const char *name;
	int cells, count, disabled, legacy, google;
	struct device_node *first, *next;
};

static int board = 1, channel;
#define of_machine_is_compatible(s) (board && !strcmp(s, "xiaomi,houji"))
#define of_device_is_compatible(n,s) (!strcmp((n)->name,s) || ((n)->google && !strcmp(s, "qcom,gpr")))
#define of_property_present(n,k) ((n)->legacy && !strcmp(k, "qcom,domain"))
#define of_property_count_u32_elems(n,k) (!strcmp(k,"reg") ? (n)->cells : -1)
#define of_property_read_u32(n,k,v) (!strcmp(k,"reg") ? (*(v) = (n)->reg, 0) : -1)
#define of_property_count_strings(n,k) (!strcmp(k,"compatible") || !strcmp(k,"qcom,glink-channels") ? (n)->count : -1)
#define of_property_match_string(n,k,v) (!strcmp(k,"qcom,glink-channels") && !strcmp(v,"adsp_apps") ? channel : -1)
#define of_property_read_string(n,k,v) (!strcmp(k,"compatible") && (n)->name ? (*(v) = (n)->name, 0) : -1)
#define for_each_available_child_of_node_scoped(n,c) \
	for (struct device_node *c=(n)->first; c; c=c->next) if (!c->disabled)

/* DRIVER */

#define REJECT(field,value) do { \
	__typeof__(field) old = field; field = value; \
	assert(houji_gpr_validate(&p) == -EINVAL); field = old; \
} while (0)

int main(void)
{
	struct device_node d[] = {
		{ .reg=3, .name="qcom,spf_core", .cells=1, .count=1 },
		{ .reg=7, .name="qcom,audio_prm", .cells=1, .count=1 },
		{ .reg=23, .name="qcom,audio-pkt", .cells=1, .count=1 },
	};
	struct device_node p = { .reg=2, .name="xiaomi,houji-gpr", .cells=1, .count=1 };
	int permutations = 0;
	assert(houji_gpr_validate(NULL) == -EINVAL);
	for (int i = 0; i < 3; i++) {
		for (int j = 0; j < 3; j++) {
			if (i == j)
				continue;
			int k = 3 - i - j;
			struct device_node other = d[i];
			other.next = NULL;
			p.first = &d[i];
			d[i].next = &d[j];
			d[j].next = &d[k];
			d[k].next = NULL;
			assert(!houji_gpr_validate(&p));
			permutations++;
			REJECT(board, 0);
			REJECT(p.name, "qcom,gpr");
			REJECT(p.google, 1);
			REJECT(p.legacy, 1);
			REJECT(p.reg, 1);
			REJECT(p.cells, 0);
			REJECT(p.count, 2);
			REJECT(channel, -1);
			REJECT(channel, 1);
			REJECT(d[k].next, &other);
			other.disabled = 1;
			d[k].next = &other;
			assert(!houji_gpr_validate(&p));
			d[k].next = NULL;
			REJECT(d[j].next, NULL);
			REJECT(d[i].disabled, 1);
			REJECT(d[i].name, NULL);
			REJECT(d[i].name, d[j].name);
			REJECT(d[i].count, 2);
			REJECT(d[i].cells, 0);
			REJECT(d[i].cells, 2);
			REJECT(d[i].reg, UINT32_MAX);
			for (u32 id = 0; id < 256; id++)
				if (id != d[i].reg)
					REJECT(d[i].reg, id);
		}
	}
	assert(permutations == 6);
	puts("PASS 6 GPR service orders, 1530 ID substitutions, malformed and conflicting DT properties");
	return 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / "test.c"
    src.write_text(model.replace("/* DRIVER */", body))
    exe = src.with_suffix(".exe" if os.name == "nt" else "")
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) + [
        "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
        "-I", str(root / "include"), str(src), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
