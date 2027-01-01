// SPDX-License-Identifier: GPL-2.0-only
/* Compile the real prepare routine against a recording bus. */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>

#define dev_err(...) ((void)0)
#define hweight32(x) __builtin_popcount(x)
#define kzalloc_objs(obj, n) (no_alloc ? NULL : calloc(n, sizeof(obj)))
#define kfree free
#define SLIM_DEVICE_MAX_PORTS 32
#define for_each_set_bit(i, p, n) for (i = 0; i < (n); i++) if (*(p) & (1UL << i))
enum { SNDRV_PCM_STREAM_PLAYBACK, SLIM_PROTO_ISO, SLIM_PROTO_PUSH, SLIM_PROTO_PULL,
       SLIM_PORT_DISCONNECTED, SLIM_CH_DATA_FMT_NOT_DEFINED, SLIM_CH_AUX_FMT_NOT_APPLICABLE,
       SLIM_CH_STATE_ALLOCATED, SLIM_PORT_SINK, SLIM_PORT_SOURCE };
struct slim_framer { int superfreq; };
struct slim_controller { struct slim_framer *a_framer; };
struct slim_device { struct slim_controller *ctrl; };
struct slim_port { int state, id, direction; struct { int id, prrate, state, data_fmt, aux_fmt; } ch; };
struct slim_stream_runtime {
	struct slim_device *dev;
	struct slim_port *ports;
	int num_ports, rate, bps, direction, prot, ratem;
};
struct slim_stream_config { unsigned long port_mask; unsigned int rate, ch_count, *chs; int bps, direction; };
static int live, fail, no_alloc, calls;
static int slim_get_prate_code(int rate) { return rate == 48000 ? 3 : -EINVAL; }
static int slim_connect_port_channel(struct slim_stream_runtime *rt, struct slim_port *p)
{
	assert(p == rt->ports + live && p->id == live && p->ch.id == 64 + live);
	if (++calls == fail)
		return -ETIMEDOUT;
	live++;
	return 0;
}
static int slim_disconnect_port(struct slim_stream_runtime *rt, struct slim_port *p)
{
	assert(live && p == rt->ports + live - 1);
	live--;
	return -EIO;
}

/* DRIVER BODY */

int main(void)
{
	struct slim_framer f = { 4000 };
	struct slim_controller ctrl = { &f };
	struct slim_device dev = { &ctrl };
	struct slim_stream_runtime rt = { .dev = &dev };
	unsigned int ids[32];
	struct slim_stream_config c = { 3, 48000, 2, ids, 16, 0 };
	int trials = 0;

	for (int i = 0; i < 32; i++)
		ids[i] = 64 + i;
	ctrl.a_framer = NULL;
	assert(slim_stream_prepare(&rt, &c) == -ENODEV);
	ctrl.a_framer = &f;
	no_alloc = 1;
	assert(slim_stream_prepare(&rt, &c) == -ENOMEM);
	no_alloc = 0;
	c.rate = 1234;
	assert(slim_stream_prepare(&rt, &c) == -EINVAL);
	c.rate = 48000;
	c.ch_count = 1;
	assert(slim_stream_prepare(&rt, &c) == -EINVAL);
	assert(!rt.ports && !rt.num_ports && !calls);
	for (int n = 1; n <= 32; ++n) {
		c.port_mask = 0xffffffffU >> (32 - n);
		c.ch_count = n;
		for (int pos = 1; pos <= n; ++pos) {
			calls = 0;
			fail = pos;
			assert(slim_stream_prepare(&rt, &c) == -ETIMEDOUT);
			assert(!live && !rt.ports && !rt.num_ports && calls == pos);
			fail = calls = 0;
			assert(!slim_stream_prepare(&rt, &c));
			assert(live == n && rt.num_ports == n && rt.ports && calls == n);
			assert(slim_stream_prepare(&rt, &c) == -EINVAL);
			free(rt.ports);
			rt.ports = NULL;
			rt.num_ports = live = 0;
			trials++;
		}
	}
	assert(trials == 528);
	printf("PASS %d connection error, rollback and retry scenarios\n", trials);
	return 0;
}
