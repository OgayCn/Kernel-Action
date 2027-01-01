#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Drive SPF commands and the real callback using a synchronous model of GPR."""
import os
from pathlib import Path
import shlex
import subprocess as sp
import sys
import tempfile

root = Path(sys.argv[1]) / "techpacks-conn/src/audio-kernel"
header = (root / "include/ipc/gpr-lite.h").read_text()
source = (root / "dsp/spf-core.c").read_text()
fields = header[header.index("#define GPR_PKT_VER\t"):header.index("#define GPR_HDR_SIZE")]
packet = header[header.index("struct gpr_hdr {"):header.index("/* Bits 0 to 15")]
types = source[source.index("#define Q6_READY_TIMEOUT_MS"):source.index("struct spf_core_private {")]
commands = source[source.index("static bool spf_accept"):source.index("bool spf_core_is_apm_ready(")]
assert "cancel_work_sync(&priv->enumerate)" in source
assert "of_platform_depopulate(&pdev->dev)" in source
model = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
typedef uint8_t u8;
#define __packed __attribute__((packed))
#define DECLARE_FLEX_ARRAY(t, name) t name[]
struct gpr_device { void *dev; };
struct completion { int n; };
typedef int spinlock_t;
#define spin_lock_irqsave(lock, f) do { (f) = 0; assert(!(*(lock))++); } while (0)
#define spin_unlock_irqrestore(lock, f) assert(!(f) && !--*(lock))
#define reinit_completion(p) ((p)->n = 0)
#define complete(p) assert(++(p)->n == 1)
#define lockdep_assert_held(lock)
#define dev_get_drvdata(d) (*(d))
#define msecs_to_jiffies(ms) (ms)
static u32 spf_sequence, wait_time;
static void wait_for_completion_timeout(struct completion *c, u32 ms)
{
	wait_time = ms;
	assert(c->n == 0 || c->n == 1);
}

static u32 get_unaligned_le32(const void *b)
{
	const u8 *p = b;
	return p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24;
}

/* TYPES */
static int houji_gpr_send_pkt(struct gpr_device *adev, struct gpr_pkt *pkt);
/* DRIVER */
static int mode, payload_bytes, extra;
static u32 state;
static int houji_gpr_send_pkt(struct gpr_device *adev, struct gpr_pkt *pkt)
{
	struct gpr_hdr h = pkt->hdr;
	struct {
		struct gpr_hdr reply;
		u32 data[12];
	} message = {0};
	struct gpr_hdr *r = &message.reply;
	bool query = h.opcode == APM_CMD_GET_SPF_STATE;
	assert(!h.reserved && !h.client_data && h.token);
	assert(GPR_PKT_GET_PACKET_BYTE_SIZE(h.header) == 24);
	assert(GPR_PKT_GET_HEADER_BYTE_SIZE(h.header) == 24);
	assert(h.src_port == 3 && h.dst_port == 1);
	assert(h.src_domain_id == 3 && h.dst_domain_id == 2);
	if (mode == 1)
		return -EIO;
	r->token = h.token;
	r->src_port = h.dst_port;
	r->dst_port = h.src_port;
	r->src_domain_id = h.dst_domain_id;
	r->dst_domain_id = h.src_domain_id;
	r->opcode = query ? APM_CMD_RSP_GET_SPF_STATE : GPR_IBASIC_RSP_RESULT;
	r->header = ((24u + extra * 4 + payload_bytes) << 8) | ((6 + extra) << 4);
	message.data[extra] = query ? state : APM_CMD_CLOSE_ALL;
	message.data[extra + 1] = state;
	switch (mode) {
	case 2: r->token--; break;
	case 3: r->src_port++; break;
	case 4: r->dst_domain_id++; break;
	case 5: r->src_domain_id++; break;
	case 6: r->dst_port++; break;
	case 7: r->opcode = query ? GPR_IBASIC_RSP_RESULT : APM_CMD_RSP_GET_SPF_STATE; break;
	case 8: r->header = 8u << 8; break;
	case 9:
		if (query)
			r->opcode = APM_CMD_GET_SPF_STATE;
		else
			message.data[extra] = APM_CMD_GET_SPF_STATE;
		break;
	case 10: r->header = (24u << 8) | (7 << 4); break;
	}
	assert(!spf_core_callback(adev, r));
	assert(!spf_core_callback(adev, r));
	return 24;
}

int main(void)
{
	struct gpr_device dev;
	struct spf_core core = { .adev = &dev };
	const u32 states[] = {0, 1, 2, UINT32_MAX, 0x100};
	int cases = 0;
	dev.dev = &core;
	for (int q = 0; q < 2; q++)
	for (int s = 0; s < 5; s++)
	for (extra = 0; extra <= 9; extra++)
	for (payload_bytes = 0; payload_bytes <= 8; payload_bytes++)
	for (mode = 0; mode <= 10; mode++) {
		wait_time = 0;
		state = states[s];
		int rc = spf_command(&core, q ? APM_CMD_GET_SPF_STATE : APM_CMD_CLOSE_ALL,
				     q ? Q6_READY_TIMEOUT_MS : Q6_CLOSE_ALL_TIMEOUT_MS);
		int expected = q ? (state == 1 ? 0 : -EAGAIN) : (state ? -EIO : 0);
		if (mode || payload_bytes < (q ? 4 : 8))
			expected = mode == 1 ? -EIO : -ETIMEDOUT;
		assert(rc == expected);
		assert(wait_time == (mode == 1 ? 0u : q ? 1000u : 5000u));
		assert(!core.pending && !core.rx_lock);
		cases++;
	}
	printf("PASS %d SPF command and response combinations including stale and duplicate replies\n", cases);
	return 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / "test.c"
    src.write_text(model.replace("/* TYPES */", fields + packet + types).replace("/* DRIVER */", commands))
    exe = src.with_suffix(".exe" if os.name == "nt" else "")
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) + [
        "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
