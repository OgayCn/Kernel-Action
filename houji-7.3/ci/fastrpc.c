// SPDX-License-Identifier: GPL-2.0-only
/* No real transport or hardware. Force a response inside rpmsg_send(). */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint32_t u32;
typedef uint64_t u64;
#define __maybe_unused
#define HZ 100
#define PAGE_SIZE 4096
#define TASK_INTERRUPTIBLE 1
#define TASK_FREEZABLE 8
#define READ_ONCE(v) (v)
#define GENMASK_ULL(hi, lo) ((UINT64_MAX >> (63 - (hi))) & (UINT64_MAX << (lo)))
#define GENMASK GENMASK_ULL
#define FIELD_GET(mask, val) (((val) & (mask)) >> __builtin_ctzll(mask))
#define roundup(x, n) (((x) + (n) - 1) / (n) * (n))
#define dev_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#define dev_get_drvdata(d) ((d)->data)
#define list_for_each_entry(f, list, field) for (f = *(list); f; f = f->next)
#define spin_lock_irqsave(l, f) do { assert(!locked); locked = 1; (f) = 0; } while (0)
#define spin_unlock_irqrestore(l, f) do { assert(locked && !(f)); locked = 0; } while (0)

struct device { struct fastrpc_channel_ctx *data; };
struct rpmsg_device { struct device dev; int ept; };
struct fastrpc_session_ctx { int dummy; };
struct fastrpc_msg { u64 ctx, addr, size; u32 client_id, tid, handle, sc; };
struct fastrpc_invoke_rsp { u64 ctx; int retval; };
struct fastrpc_channel_ctx {
	struct rpmsg_device *rpdev;
	struct fastrpc_user *users;
	bool sensor_pm;
	int ctx_idr;
};
struct fastrpc_user {
	struct fastrpc_channel_ctx *cctx;
	struct fastrpc_user *next;
	int client_id, pd;
	bool listener_pending;
	u64 listener_generation;
};
struct fastrpc_invoke_ctx {
	struct fastrpc_user *fl;
	struct fastrpc_msg msg;
	struct { u64 dma_addr; } *buf;
	u64 ctxid, msg_sz;
	u32 sc;
	int work, put_work, retval, refs;
	bool sensor_next, is_work_done;
};

static struct { int pid; } task, *current = &task;
static struct rpmsg_device dev;
static struct fastrpc_channel_ctx chan = { .rpdev = &dev, .sensor_pm = true };
static struct fastrpc_invoke_ctx *active;
static int locked, suspending, how, reply_early, send_error, wake_events, signal_error;

static int rpmsg_send(int ept, void *msg, size_t size);
static bool pm_suspend_in_progress(void) { assert(locked); return suspending; }
static void pm_wakeup_dev_event(struct device *d, int ms, bool hard)
{
	assert(!locked && d == &dev.dev && ms == 50 && hard);
	wake_events++;
}
static void complete(int *c) { assert(!locked); (*c)++; }
static void schedule_work(int *w) { assert(!locked); (*w)++; }
static void fastrpc_context_get(struct fastrpc_invoke_ctx *ctx) { ctx->refs++; }
static void fastrpc_context_put(struct fastrpc_invoke_ctx *ctx) { ctx->refs--; }
static int wait_for_completion_state(int *work, int state)
{
	assert(state == (TASK_INTERRUPTIBLE | TASK_FREEZABLE));
	how = 1;
	return signal_error;
}
static int wait_for_completion_timeout(int *work, int ticks)
{
	assert(ticks == 10 * HZ);
	how = 2;
	return *work;
}
static int wait_for_completion_interruptible(int *work) { how = 3; return signal_error; }
static struct fastrpc_invoke_ctx *idr_find(int *table, unsigned long slot)
{
	assert(locked && table == &chan.ctx_idr);
	return slot == 5 ? active : NULL;
}
#include "sensor.inc"

static int reply(u64 id, int result)
{
	struct fastrpc_invoke_rsp rsp = { .ctx = id, .retval = result };
	return fastrpc_rpmsg_callback(&dev, &rsp, sizeof(rsp), NULL, 0);
}

static int rpmsg_send(int ept, void *packet, size_t size)
{
	struct fastrpc_msg *msg = packet;

	assert(!locked && size == sizeof(*msg));
	assert(msg->ctx == (active->ctxid | active->fl->pd));
	if (reply_early)
		assert(!reply(msg->ctx, 0));
	return send_error;
}

static int send_next(struct fastrpc_user *fl, int kernel, int handle, u32 method)
{
	static struct fastrpc_invoke_ctx ctx;
	static u64 seq;

	active = &ctx;
	ctx = (struct fastrpc_invoke_ctx) {
		.fl = fl, .sc = (method << 24) | (3U << 29) | 0x20400,
		.ctxid = (++seq << 16) | (5 << 8),
	};
	return fastrpc_invoke_send(NULL, &ctx, kernel, handle);
}

int main(void)
{
	struct fastrpc_user b = { .cctx = &chan, .pd = 2 };
	struct fastrpc_user a = { .cctx = &chan, .next = &b, .pd = 2 };
	struct fastrpc_invoke_rsp bad = {};
	chan.users = &a;
	assert(!fastrpc_pm_prepare(&dev.dev));
	dev.dev.data = &chan;
	for (int enabled = 0; enabled <= 1; ++enabled)
		for (int kernel = 0; kernel <= 1; ++kernel)
			for (int pd = 0; pd <= 4; ++pd)
				for (int handle = 1; handle < 6; ++handle)
					for (int method = 0; method < 32; ++method) {
						chan.sensor_pm = enabled;
						a.pd = pd;
						assert(!send_next(&a, kernel, handle, method));
						bool target = enabled && !kernel && pd == 2 && handle == 3 && method == 4;
						assert(active->sensor_next == target);
						assert(fastrpc_wait_for_response(active, kernel) == (kernel ? -ETIMEDOUT : 0));
						assert(how == (kernel ? 2 : target ? 1 : 3));
					}
	a.pd = 2;
	assert(!send_next(&a, 0, 3, 4));
	assert(!fastrpc_pm_prepare(&dev.dev));
	signal_error = -EINTR;
	assert(fastrpc_wait_for_response(active, 0) == -EINTR && how == 1);
	signal_error = 0;
	assert(fastrpc_rpmsg_callback(&dev, &bad, 0, NULL, 0) == -EINVAL);
	assert(!reply(FASTRPC_DSP_PD_NOTIFY_CTX, 0));
	assert(reply(0, 0) == -ENOENT);
	assert(!reply(active->msg.ctx - (1ULL << 16), 0));
	assert(!active->work && !a.listener_pending && !wake_events);
	assert(!reply(active->msg.ctx, -1));
	assert(active->work == 1 && active->put_work == 1 && !a.listener_pending);
	assert(!send_next(&a, 0, 3, 4));
	assert(!reply(active->msg.ctx, 0));
	assert(a.listener_pending && !wake_events && fastrpc_pm_prepare(&dev.dev) == -EBUSY);
	send_error = -EIO;
	assert(send_next(&a, 0, 3, 4) == -EIO && !active->refs && a.listener_pending);
	send_error = 0;
	assert(!send_next(&a, 0, 3, 3) && a.listener_pending);
	assert(!send_next(&a, 0, 3, 4) && !a.listener_pending);
	assert(!fastrpc_pm_prepare(&dev.dev));
	suspending = 1;
	assert(!reply(active->msg.ctx, 0));
	assert(wake_events == 1 && a.listener_pending);
	reply_early = 1;
	for (int i = 0; i < 64; ++i) {
		assert(!send_next(&a, 0, 3, 4));
		assert(a.listener_pending && a.listener_generation == (u64)i + 3);
		assert(fastrpc_pm_prepare(&dev.dev) == -EBUSY);
	}
	assert(wake_events == 65);
	suspending = 0;
	assert(!send_next(&b, 0, 3, 4) && b.listener_pending);
	reply_early = 0;
	assert(!send_next(&a, 0, 3, 4) && !a.listener_pending);
	assert(fastrpc_pm_prepare(&dev.dev) == -EBUSY);
	a.next = NULL;
	assert(!fastrpc_pm_prepare(&dev.dev) && !locked);
	puts("PASS FastRPC: 3200 selectors, send failure, stale replies, freeze wait, 64 early replies, close");
	return 0;
}
