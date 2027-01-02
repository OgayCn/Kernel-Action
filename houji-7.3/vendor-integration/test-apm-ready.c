// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint32_t u32;
typedef struct { int id; } gpr_device_t;
struct gpr_hdr { u32 token, opcode, src_domain, dest_domain, src_port, dest_port; };
struct gpr_pkt { struct gpr_hdr hdr; };
struct gpr_resp_pkt { struct gpr_hdr hdr; void *payload; int payload_size; };
struct gpr_ibasic_rsp_result_t { u32 opcode, status; };
struct q6apm { int lock; gpr_device_t *gdev; u32 state; };
static struct q6apm *g_apm;
static struct gpr_pkt packet;
static gpr_device_t svc, other;
static int transport, first, second, sent;
enum { APM_CMD_GET_SPF_STATE = 0x01001021, APM_CMD_RSP_GET_SPF_STATE = 0x02001007,
       GPR_BASIC_RSP_RESULT = 0x02001005, HZ = 100 };
#define DEFINE_MUTEX(name) int name
#define DEFINE_SPINLOCK(name) int name
#define DECLARE_COMPLETION(name) int name
#define lockdep_assert_held(p) assert(*(p) == 1)
#define __free(x)
#define IS_ERR(p) (!(p))
#define spin_lock_irqsave(p, f) do { assert(!*(p)); *(p) = 1; (f) = 7; } while (0)
#define spin_unlock_irqrestore(p, f) do { assert(*(p) && (f) == 7); *(p) = 0; } while (0)
#define complete(p) do { assert(!*(p) && apm_reply_lock); *(p) = 1; } while (0)
#define reinit_completion(p) (*(p) = 0)
static int *acquire(int *p) { assert(!*p); *p = 1; return p; }
static void release(int **p) { assert(**p == 1); **p = 0; }
#define guard(x) int *held __attribute__((cleanup(release))) = acquire
static u32 get_unaligned_le32(const void *p)
{
	u32 val;
	memcpy(&val, p, sizeof(val));
	return val;
}
static struct gpr_pkt *audioreach_alloc_apm_cmd_pkt(int n, u32 opcode, u32 token)
{
	assert(!n && opcode == APM_CMD_GET_SPF_STATE && token);
	packet.hdr = (struct gpr_hdr){ token, opcode, 3, 2, 7, 1 };
	return transport == 1 ? NULL : &packet;
}
static int gpr_send_pkt(gpr_device_t *dev, const struct gpr_pkt *pkt);
static int wait_for_completion_timeout(int *done, int limit);

/* tested */

static void deliver(int event)
{
	struct gpr_hdr *h = &packet.hdr;
	u32 payload[2] = {1, 0};
	struct gpr_resp_pkt data = {
		{ h->token, APM_CMD_RSP_GET_SPF_STATE, 2, 3, 1, 7 }, payload, 4
	};
	gpr_device_t *dev = &svc;
	switch (event) {
	case 0: return;
	case 1: break;
	case 2: payload[0] = 0; break;
	case 3: payload[0] = UINT32_MAX; break;
	case 4: data.hdr.token--; break;
	case 5: data.hdr.src_port++; break;
	case 6: data.hdr.dest_port++; break;
	case 7: data.hdr.src_domain++; break;
	case 8: data.hdr.dest_domain++; break;
	case 9: dev = &other; break;
	case 10: data.payload_size = 3; break;
	case 11: data.payload_size = -1; break;
	case 12: data.payload = NULL; break;
	case 13: data.hdr.opcode++; break;
	case 14: case 15: case 16: case 17:
		data.hdr.opcode = GPR_BASIC_RSP_RESULT;
		data.payload_size = event == 16 ? 7 : 8;
		payload[0] = event == 17 ? 123 : APM_CMD_GET_SPF_STATE;
		payload[1] = event != 15;
		break;
	default: assert(0);
	}
	apm_state_reply(dev, &data);
}

static int gpr_send_pkt(gpr_device_t *dev, const struct gpr_pkt *pkt)
{
	assert(dev == &svc && pkt == &packet && g_apm->lock && apm_service_lock && !apm_reply_lock);
	sent++;
	deliver(first);
	return transport == 2 ? -5 : 24;
}
static int wait_for_completion_timeout(int *done, int limit)
{
	assert(g_apm->lock && apm_service_lock && !apm_reply_lock && limit == 5*HZ);
	deliver(second);
	return transport != 3 && *done;
}
static int decision(int n)
{
	if (n == 1) return 1;
	if (n == 2 || n == 3 || n == 14) return 0;
	return -1;
}
int main(void)
{
	struct q6apm a = { .gdev = &svc };
	int cases = 0;
	assert(!q6apm_is_adsp_ready() && !sent);
	g_apm = &a;
	apm_sequence = UINT32_MAX;
	for (a.state = 0; a.state < 2; a.state++)
	for (transport = 0; transport < 4; transport++)
	for (first = 0; first < 18; first++)
	for (second = 0; second < 18; second++) {
		int status = decision(first);
		if (status == -1) status = decision(second);
		sent = 0;
		bool ready = q6apm_is_adsp_ready();
		assert(ready == (!transport && status == 1));
		assert(sent == (transport != 1) && !a.lock && !apm_service_lock && !apm_reply_lock);
		assert(!apm_pending.target);
		bool before = apm_pending.ready;
		deliver(1);
		deliver(2);
		assert(before == apm_pending.ready);
		cases++;
	}
	g_apm = NULL;
	assert(!q6apm_is_adsp_ready() && !apm_service_lock);
	printf("PASS Google APM SPF %d cases, stale state, late replies, endpoints, errors and wrap\n", cases);
	return 0;
}
