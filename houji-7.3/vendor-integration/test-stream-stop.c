// SPDX-License-Identifier: GPL-2.0-only
/* Transport recorder only. Not linked into the kernel or any module. */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef uint8_t u8;
#define SLIM_MSGQ_BUF_LEN 40
#define SLIM_MSG_RL_MASK 31
#define SLIM_MSG_MT_DEST_REFERRED_USER 2
#define SLIM_MSG_DEST_LOGICALADDR 0
#define SLIM_LA_MGR 0xff
#define SLIM_USR_MC_CHAN_CTRL 0x23
#define SLIM_USR_MC_RECONFIG_NOW 0x24
#define SLIM_MSG_MC_RECONFIGURE_NOW 0x5f
#define DEFINE_SLIM_BCAST_TXN(name, ...) struct slim_msg_txn name = {0}
#define container_of(p, type, field) ((type *)((char *)(p) - offsetof(type, field)))

struct slim_val_inf { u8 num_bytes; u8 *rbuf; const u8 *wbuf; };
struct slim_msg_txn { u8 mt, dt, mc, la, rl, tid; struct slim_val_inf *msg; };
struct slim_stream_runtime;
struct slim_controller { int (*disable_stream)(struct slim_stream_runtime *); };
struct qcom_slim_ngd_ctrl { int stream_lock; struct slim_controller ctrl; };
struct slim_device { struct slim_controller *ctrl; u8 laddr; };
struct slim_port { struct { u8 id; } ch; };
struct slim_stream_runtime { struct slim_device *dev; int num_ports; struct slim_port *ports; };

static int locked, pending, calls, allocs, releases, stops, generic, disconnected, freed;
static int fault, width;
static void mutex_lock(int *m) { assert(!*m && !locked); *m = locked = 1; }
static void mutex_unlock(int *m) { assert(*m && locked && !pending); *m = locked = 0; }
static int slim_alloc_txn_tid(struct slim_controller *c, struct slim_msg_txn *t)
{
	assert(c && locked && !pending);
	allocs++;
	if (fault == allocs * 2 - 1)
		return -ENOSPC;
	pending = t->tid = (u8)(40 + allocs);
	return 0;
}
static void slim_free_txn_tid(struct slim_controller *c, struct slim_msg_txn *t)
{
	assert(c && locked && pending && t->tid == pending);
	releases++;
	pending = 0;
}
static int qcom_slim_ngd_xfer_msg_sync(struct slim_controller *c, struct slim_msg_txn *t)
{
	const u8 *p = t->msg->wbuf;
	assert(locked && c && pending == t->tid && t->msg->rbuf && p);
	assert(t->la == SLIM_LA_MGR && t->mt == SLIM_MSG_MT_DEST_REFERRED_USER);
	assert(t->dt == SLIM_MSG_DEST_LOGICALADDR && t->rl == t->msg->num_bytes + 4);
	calls++;
	if (calls == 1) {
		assert(t->mc == SLIM_USR_MC_CHAN_CTRL && t->msg->num_bytes == 2 + width);
		assert(p[0] == 0x85 && p[1] == 41);
		for (int i = 0; i < width; i++)
			assert(p[i + 2] == 17 + i);
	} else {
		assert(calls == 2 && t->mc == SLIM_USR_MC_RECONFIG_NOW);
		assert(t->msg->num_bytes == 2 && p[0] == 42 && p[1] == 0x25);
	}
	if (fault == 2 * calls)
		return -ETIMEDOUT;
	slim_free_txn_tid(c, t);
	return 0;
}
static int qcom_slim_ngd_activate(struct slim_stream_runtime *rt)
{
	assert(locked && rt);
	return -EAGAIN;
}
static int slim_do_transfer(struct slim_controller *c, struct slim_msg_txn *t)
{
	assert(c && t && !locked && !pending && calls == 2);
	generic++;
	return 0;
}
static int slim_deactivate_remove_channel(struct slim_stream_runtime *rt, struct slim_port *p)
{
	assert(!locked && rt->ports + stops == p);
	stops++;
	return 0;
}
static int slim_disconnect_port(struct slim_stream_runtime *rt, struct slim_port *p)
{
	assert(!locked && !freed && rt->ports + disconnected == p);
	disconnected++;
	return fault == 5 && disconnected == 1 ? -EIO : 0;
}
static void kfree(void *ptr)
{
	assert(!freed && ptr);
	free(ptr);
	freed++;
}

/* DRIVER BODIES */

static void exercise(int rate, bool rx, int n, int fail)
{
	struct qcom_slim_ngd_ctrl ngd = { .ctrl.disable_stream = qcom_slim_ngd_disable_stream };
	struct slim_device dev = { &ngd.ctrl, 0x25 };
	struct slim_stream_runtime rt = { &dev, n, calloc(n, sizeof(struct slim_port)) };
	bool early = rx && (rate == 44100 || rate == 88200);
	int ret;

	assert(rt.ports);
	for (int i = 0; i < n; i++)
		rt.ports[i].ch.id = 17 + i;
	width = n;
	fault = fail;
	calls = allocs = releases = stops = generic = disconnected = freed = 0;
	assert(!pending && !locked);
	assert(slim_stream_unprepare_disconnect_port(&rt, false, false) == -EINVAL);
	assert(qcom_slim_ngd_enable_stream(&rt) == -EAGAIN && !locked);
	if (early) {
		ret = slim_stream_unprepare_disconnect_port(&rt, true, false);
		assert(ret == (fail == 5 ? -EIO : 0) && disconnected == n);
	}
	assert(rt.ports && rt.num_ports == n);
	ret = slim_stream_disable(&rt);
	assert(!pending && !locked && !freed && calls == releases);
	if (fail >= 1 && fail <= 4) {
		assert(ret == ((fail & 1) ? -ENOSPC : -ETIMEDOUT));
		assert(calls == fail / 2 && allocs == (fail + 1) / 2);
		assert(!stops && !generic);
		if (!early)
			assert(!slim_stream_unprepare_disconnect_port(&rt, true, false));
	} else {
		assert(!ret && calls == 2 && stops == n && generic == 2);
	}
	assert(!slim_stream_unprepare_disconnect_port(&rt, false, true));
	assert(!rt.ports && !rt.num_ports && freed == 1);
	assert(slim_stream_unprepare_disconnect_port(&rt, false, true) == -EINVAL);
	assert(slim_stream_disable(&rt) == -EINVAL);
}

int main(void)
{
	int rates[] = { 44100, 48000, 88200, 96000 };
	int widths[] = { 1, 2, 23 };
	int trials = 0;
	struct qcom_slim_ngd_ctrl ngd = {0};
	struct slim_device dev = { &ngd.ctrl, 1 };
	struct slim_stream_runtime rt = { &dev, 24, calloc(24, sizeof(struct slim_port)) };

	assert(rt.ports && qcom_slim_ngd_disable_stream(&rt) == -EMSGSIZE);
	assert(qcom_slim_ngd_enable_stream(&rt) == -EMSGSIZE && !locked);
	assert(qcom_slim_ngd_disable_stream(NULL) == -EINVAL);
	assert(slim_stream_unprepare_disconnect_port(NULL, true, true) == -EINVAL);
	assert(!slim_stream_unprepare(&rt) && freed == 1 && disconnected == 24);
	assert(slim_stream_unprepare(&rt) == -EINVAL);
	for (int i = 0; i < 4; i++)
		for (int j = 0; j < 3; j++)
			for (int rx = 0; rx < 2; rx++)
				for (int fault_id = 0; fault_id < 6; fault_id++) {
					if (fault_id == 5 && !(rx && (i == 0 || i == 2)))
						continue;
					exercise(rates[i], rx, widths[j], fault_id);
					trials++;
				}
	assert(trials == 126);
	printf("PASS %d NGD stop and cleanup scenarios plus boundary checks\n", trials);
	return 0;
}
