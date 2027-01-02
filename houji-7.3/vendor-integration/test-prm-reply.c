// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
typedef u32 atomic_t;
typedef int spinlock_t;
typedef struct { int id; } gpr_device_t;
struct mutex { int held; };
struct completion { int done; };
struct gpr_hdr { u32 token, opcode, src_domain, dest_domain, src_port, dest_port; };
struct gpr_pkt { struct gpr_hdr hdr; };
struct gpr_resp_pkt { struct gpr_hdr hdr; void *payload; int payload_size; };
enum { GPR_BASIC_RSP_RESULT = 0x02001005, HZ = 100 };
#define ATOMIC_INIT(v) (v)
#define atomic_inc_return(p) (++*(p))
#define dev_err_ratelimited(...) ((void)0)
#define spin_lock_irqsave(p, f) do { assert(!*(p)); *(p) = 1; (f) = 7; } while (0)
#define spin_unlock_irqrestore(p, f) do { assert(*(p) && (f) == 7); *(p) = 0; } while (0)
#define complete(p) do { assert(!(p)->done && prm->rx_lock); (p)->done = 1; } while (0)
#define reinit_completion(p) ((p)->done = 0)
static struct mutex *acquire(struct mutex *p) { assert(!p->held); p->held = 1; return p; }
static void release(struct mutex **p) { assert((*p)->held); (*p)->held = 0; }
#define guard(x) struct mutex *held __attribute__((cleanup(release))) = acquire
static u32 get_unaligned_le32(const void *p)
{
	u32 val;
	memcpy(&val, p, sizeof(val));
	return val;
}
static int gpr_send_pkt(gpr_device_t *dev, const struct gpr_pkt *pkt);
static int wait_for_completion_timeout(struct completion *done, int limit);

/* tested */

/* The sender owns the instance. Callbacks use its current context, as on GPR.
 * A static singleton caused GCC 13/14 to mark the unlocked wait unreachable.
 */
static struct q6prm *context;
#define live (*context)
static int first, second, transport;
static u32 low, previous;

static void deliver(int event)
{
	struct gpr_hdr *h = &live.request;
	u32 args[2] = { live.resource, 0 };
	struct gpr_resp_pkt data = {
		{ h->token, live.response, 2, 3, 5, 6 }, args, 8
	};
	switch (event) {
	case 0: return;
	case 1: break;
	case 2: args[1] = 1; break;
	case 3: args[0]++; break;
	case 4: data.hdr.token = previous; break;
	case 5: data.hdr.src_port++; break;
	case 6: data.hdr.dest_port++; break;
	case 7: data.hdr.src_domain++; break;
	case 8: data.hdr.dest_domain++; break;
	case 9: data.hdr.opcode++; break;
	case 10: data.payload_size = 7; break;
	case 11: data.payload_size = -1; break;
	case 12: data.payload = NULL; break;
	case 13: case 14: case 15:
		data.hdr.opcode = GPR_BASIC_RSP_RESULT;
		args[0] = event == 15 ? 23 : h->opcode;
		args[1] = event != 14;
		break;
	default: assert(0);
	}
	q6prm_reply(&live, &data);
}
static int gpr_send_pkt(gpr_device_t *dev, const struct gpr_pkt *pkt)
{
	assert(dev == live.gdev && live.lock.held && !live.rx_lock && live.pending);
	assert((pkt->hdr.token & 0xfff) == low && pkt->hdr.token >> 12);
	assert(live.request.token == pkt->hdr.token && previous != pkt->hdr.token);
	deliver(first);
	return transport == 1 ? -EBUSY : 24;
}
static int wait_for_completion_timeout(struct completion *done, int limit)
{
	assert(live.lock.held && !live.rx_lock && limit == 5*HZ && done == &live.done);
	deliver(second);
	return transport != 2 && done->done;
}
static int decision(int n)
{
	if (n == 1) return 0;
	if (n == 2 || n == 13) return -EINVAL;
	return -ETIMEDOUT;
}
int main(void)
{
	int cases = 0;
	gpr_device_t dev = {0};
	struct q6prm model = {0};
	context = &model;
	live.gdev = &dev;
	prm_sequence = 0xffffe;
	const u32 resources[] = { 0x08001032, 0x08001a6e, 0x0800102c };
	for (int r = 0; r < 3; r++)
	for (u32 off = 0; off < 2; off++)
	for (low = 0; low <= 0xfff; low += 0x555)
	for (transport = 0; transport < 3; transport++)
	for (first = 0; first < 16; first++)
	for (second = 0; second < 16; second++) {
		struct gpr_pkt pkt = { {low, 0x0100100f + off, 3, 2, 6, 5} };
		int want = decision(first);
		if (want == -ETIMEDOUT) want = decision(second);
		if (transport == 1) want = -EBUSY;
		if (transport == 2) want = -ETIMEDOUT;
		int rc = q6prm_send_cmd_sync(&live, &pkt, 0x02001002 + off, resources[r]);
		assert(rc == want && !live.pending && !live.lock.held && !live.rx_lock);
		int before = live.result;
		deliver(1);
		deliver(2);
		assert(before == live.result);
		previous = pkt.hdr.token;
		cases++;
	}
	assert(cases == 18432);
	context = NULL;
	printf("PASS Google PRM %d cases, resources, request/release, stale and duplicate replies, wrap\n", cases);
	return 0;
}
