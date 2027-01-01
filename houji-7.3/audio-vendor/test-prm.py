#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Verify the PRM state machine with synchronous transport and timeout injection."""
from pathlib import Path
import os
import re
import shlex
import subprocess as sp
import sys
import tempfile

audio = Path(sys.argv[1]) / "techpacks-conn/src/audio-kernel"
prm = (audio / "dsp/audio_prm.c").read_text()
api = (audio / "include/dsp/audio_prm.h").read_text()
service = (audio / "include/bindings/qcom,gpr.h").read_text()
gpr = (audio / "include/ipc/gpr-lite.h").read_text()
commands = prm[prm.index("#define TIMEOUT_MS"):prm.index("void audio_prm_set_lpi_logging_status")]
defs = "\n".join(re.findall(r"^#define (?:PRM_MODULE_INSTANCE_ID|PRM_CMD_\w+|PARAM_ID_RSC_\w+) .+$", api, re.M))
fields = gpr[gpr.index("#define GPR_PKT_VER\t"):gpr.index("#define GPR_HDR_SIZE")]
packet = gpr[gpr.index("struct gpr_hdr {"):gpr.index("/* Bits 0 to 15")]
assert prm.index("mutex_init(&g_prm.lock)") < prm.index("gpr_driver_register(")
assert prm.index("gpr_driver_unregister(") < prm.rindex("mutex_destroy(&g_prm.lock)")
request = re.findall(r"param_id\s*=\s*(PARAM_ID_RSC_\w+);", prm)
assert len(request) == 5 and request == re.findall(r"prm_gpr_send_pkt\(pkt, (\w+)\);", prm)
model = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <errno.h>
#include <string.h>
typedef uint32_t u32;
typedef uint8_t u8;
typedef int spinlock_t, wait_queue_head_t;
struct mutex { int lock; };
struct gpr_device { int id; };
#define __packed __attribute__((packed))
#define DECLARE_FLEX_ARRAY(t, name) t name[]
#define guard(t) (void)
#define spin_lock_irqsave(p,f) do { (f)=0; assert(++*(p)==1); } while (0)
#define spin_unlock_irqrestore(p,f) assert(!(f) && --*(p)==0)
#define WRITE_ONCE(v,n) ((v)=(n))
#define READ_ONCE(v) (v)
#define GPR_SUBSYS_LOADED 1
#define gpr_get_q6_state() online
#define spf_core_is_apm_ready(ms) (++checks > retry_at)
#define msleep(ms) assert((ms)==2)
#define wake_up(p) assert(++*(p)==1)
#define msecs_to_jiffies(n) (n)
#define wait_event_timeout(w,ready,t) assert((w)==(int)(ready) && (t)==200)
static int online, checks, retry_at, mode, sent;
static u32 get_unaligned_le32(const void *p)
{
	u32 value;
	memcpy(&value, p, 4);
	return value;
}
/* PACKET */
static int houji_gpr_send_pkt(struct gpr_device *, struct gpr_pkt *);
/* COMMANDS */
static u32 response, size, ext;
static int houji_gpr_send_pkt(struct gpr_device *dev, struct gpr_pkt *pkt)
{
	struct { struct gpr_hdr hdr; u32 data[12]; } msg = {0};
	struct gpr_hdr *h = &msg.hdr;
	bool request = pkt->hdr.opcode == PRM_CMD_REQUEST_HW_RSC;
	sent++;
	assert((pkt->hdr.token & 0xfff) == 7);
	if (mode == 1)
		return -ENETRESET;
	h->token = pkt->hdr.token;
	h->src_port = 2;
	h->dst_port = 7;
	h->src_domain_id = 2;
	h->dst_domain_id = 3;
	h->header = ((24 + 4 * ext + size) << 8) | ((6 + ext) << 4);
	h->opcode = request ? PRM_CMD_RSP_REQUEST_HW_RSC : PRM_CMD_RSP_RELEASE_HW_RSC;
	msg.data[ext] = g_prm.resource;
	msg.data[ext + 1] = response;
	switch (mode) {
	case 2: h->token -= 4096; break;
	case 3: h->src_port++; break;
	case 4: h->dst_port++; break;
	case 5: h->src_domain_id++; break;
	case 6: h->dst_domain_id++; break;
	case 7: h->opcode = request ? PRM_CMD_RSP_RELEASE_HW_RSC : PRM_CMD_RSP_REQUEST_HW_RSC; break;
	case 8: msg.data[ext]++; break;
	case 9: h->opcode = GPR_IBASIC_RSP_RESULT; break;
	case 10: h->opcode = GPR_IBASIC_RSP_RESULT; msg.data[ext] = pkt->hdr.opcode; break;
	case 11: h->header = 0; break;
	}
	audio_prm_callback(dev, h);
	msg.data[ext + 1] ^= 1;
	audio_prm_callback(dev, h);
	return 24;
}
int main(void)
{
	struct gpr_device dev = {1};
	struct gpr_pkt pkt = {0};
	const u32 params[] = { PARAM_ID_RSC_CPU_LPR, PARAM_ID_RSC_HW_CORE,
			       PARAM_ID_RSC_AUDIO_HW_CLK, PARAM_ID_RSC_HW_CODEC_REG_INFO };
	int cases = 0;
	pkt.hdr.token = 7;
	assert(prm_gpr_send_pkt(&pkt, params[0]) == -ENODEV);
	g_prm.adev = &dev;
	assert(prm_gpr_send_pkt(&pkt, params[0]) == -ENETRESET);
	online = 1;
	retry_at = 4;
	assert(prm_gpr_send_pkt(&pkt, params[0]) == -EAGAIN);
	assert(checks == 4 && !is_apm_ready_check_done && !sent);
	for (int req = 0; req < 2; req++)
	for (int i = 0; i < 4; i++)
	for (int error = 0; error < 3; error++)
	for (mode = 0; mode < 12; mode++)
	for (size = 0; size <= 8; size++)
	for (ext = 0; ext < 10; ext++) {
		response = error == 2 ? UINT32_MAX : (u32)error;
		g_prm.wait = 0;
		pkt.hdr.opcode = req ? PRM_CMD_REQUEST_HW_RSC : PRM_CMD_RELEASE_HW_RSC;
		int ret = prm_gpr_send_pkt(&pkt, params[i]);
		int expected = mode == 1 ? -ENETRESET : -ETIMEDOUT;
		if ((mode == 0 || mode == 10) && size == 8)
			expected = response ? -EIO : 0;
		assert(ret == expected && !g_prm.pending && !g_prm.rx_lock);
		assert(pkt.hdr.token == 7 && checks == 5 && is_apm_ready_check_done);
		cases++;
	}
	assert(sent == cases);
	printf("PASS %d PRM transactions, APM retries, late, duplicate, wrong and truncated responses\n", cases);
	return 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / "test.c"
    src.write_text(model.replace("/* PACKET */", fields + packet + service + defs)
                   .replace("/* COMMANDS */", commands))
    exe = src.with_suffix(".exe" if os.name == "nt" else "")
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) + [
        "-std=gnu11", "-O2", "-Wall", "-Werror", str(src), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
