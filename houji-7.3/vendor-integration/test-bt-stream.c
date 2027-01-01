// SPDX-License-Identifier: GPL-2.0-only
/* Compile the real channel entry points with recording SLIMbus and power callbacks. */
#undef NDEBUG
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

struct slim_stream_runtime { int prepared; };
struct slim_stream_config {
	unsigned int bps, rate, ch_count, *chs;
	int direction;
	unsigned long port_mask;
};
struct btfm_slim_codec_dai_data {
	struct slim_stream_config sconfig;
	struct slim_stream_runtime *sruntime;
};
struct btfmslim_ch {
	unsigned int port, ch;
	struct btfm_slim_codec_dai_data dai;
};
struct btfmslim {
	int bps, direction;
	unsigned int sample_rate;
	void *slim_pgd;
	int (*vendor_port_en)(struct btfmslim *, int, int, int);
};

static int fault, btfm_feedback_ch_setting, btfm_num_ports_open, ports, configs, streams;
static char events[80];
static int next;
static void record(char ch) { assert(next < 78); events[next++] = ch; events[next] = 0; }
static void unlock(int **m) { assert(**m == 1); **m = 0; }
static int *lock(int *m) { assert(!*m); *m = 1; return m; }
#define DEFINE_MUTEX(n) int n
#define guard(type) int *held __attribute__((cleanup(unlock))) = lock
#define SLIM_DEVICE_MAX_PORTS 32
#define BIT(x) (1UL << (x))
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define IS_ERR_OR_NULL(p) (!(p) || (p) == (void *)(intptr_t)-ENOMEM)
#define swap(a,b) do { unsigned int tmp = (a); (a) = (b); (b) = tmp; } while (0)
#define BTFMSLIM_INFO(...) ((void)0)
#define msleep(x) assert(0)
static int btpower_get_chipset_version(void) { return -1; }
static void *allocate(size_t n, size_t size)
{
	if (fault == 1)
		return NULL;
	configs++;
	return calloc(n, size);
}
#define kcalloc(n, size, flags) allocate(n, size)
static void kfree(void *p) { assert(p && configs == 1); free(p); configs--; }
static struct slim_stream_runtime *slim_stream_allocate(void *dev, const char *name)
{
	assert(dev && name);
	if (fault == 2)
		return (void *)(intptr_t)-ENOMEM;
	streams++;
	return calloc(1, sizeof(struct slim_stream_runtime));
}
static int vendor_port(struct btfmslim *bt, int port, int rx, int on)
{
	int mask = 1 << port;
	assert(bt && (rx == 0 || rx == 1));
	if (on) {
		assert(!(ports & mask));
		if (fault == 3 && port == 2)
			return -EIO;
		ports |= mask;
	} else {
		assert(ports & mask);
		ports &= ~mask;
		if (fault == 9 && port == 2)
			return -EIO;
	}
	return 0;
}
static int slim_stream_prepare(struct slim_stream_runtime *rt, struct slim_stream_config *c)
{
	assert(!rt->prepared && c->ch_count == 2 && c->port_mask == (BIT(2) | BIT(5)));
	assert(c->chs[0] == 12 && c->chs[1] == 15);
	if (fault == 4)
		return -EINVAL;
	rt->prepared = 1;
	return 0;
}
static int slim_stream_enable(struct slim_stream_runtime *rt)
{
	assert(rt->prepared);
	return fault == 5 ? -EIO : 0;
}
static int slim_stream_unprepare_disconnect_port(struct slim_stream_runtime *rt,
						 bool disconnect, bool release)
{
	assert(rt->prepared);
	if (disconnect) record('D');
	if (release) { record('R'); rt->prepared = 0; }
	return fault == 8 && disconnect ? -EIO : 0;
}
static int slim_stream_disable(struct slim_stream_runtime *rt)
{
	assert(rt->prepared);
	record('S');
	return fault == 7 ? -ETIMEDOUT : 0;
}
static int slim_stream_free(struct slim_stream_runtime *rt)
{
	assert(!rt->prepared && streams == 1);
	streams--;
	free(rt);
	return 0;
}

/* CHANNEL BODIES */

static void test(unsigned int rate, int rx, int failure)
{
	struct btfmslim bt = { 16, !rx, rate, &bt, vendor_port };
	struct btfmslim_ch channels[3] = {
		{.port = 5, .ch = 15}, {.port = 2, .ch = 12}, {.port = 7, .ch = 19}
	};
	bool early = rx && (rate == 44100 || rate == 88200);
	int rc;

	channels[2].dai.sconfig.port_mask = 0x100;
	fault = failure;
	next = 0;
	btfm_feedback_ch_setting = 1;
	rc = btfm_slim_enable_ch(&bt, channels, rx, rate, 2);
	if (failure >= 1 && failure <= 5) {
		assert(rc < 0);
		assert(btfm_slim_disable_ch(&bt, channels, rx, 2) == -EINVAL);
	} else {
		assert(!rc && streams == 1 && btfm_num_ports_open == 1);
		assert(btfm_slim_enable_ch(&bt, channels, rx, rate, 2) == -EBUSY);
		assert(btfm_slim_disable_ch(&bt, channels, rx, 1) == -EINVAL);
		/* An unrelated stream changed the last global sample rate. */
		bt.sample_rate = early ? 48000 : 44100;
		rc = btfm_slim_disable_ch(&bt, channels, rx, 2);
		if (failure == 7)
			assert(rc == -ETIMEDOUT);
		else if ((failure == 8 && early) || failure == 9)
			assert(rc == -EIO);
		else
			assert(!rc);
		assert(!strcmp(events, early ? "DSR" : failure == 7 ? "SDR" : "SR"));
		assert(btfm_slim_disable_ch(&bt, channels, rx, 2) == -EINVAL);
	}
	assert(!btfm_num_ports_open && !btfm_stream_lock && !ports && !configs && !streams);
	assert(!channels[0].dai.sruntime && !channels[0].dai.sconfig.chs);
	assert(channels[2].dai.sconfig.port_mask == 0x100);
}

int main(void)
{
	int rates[] = {44100, 88200, 48000, 96000};
	int trials = 0;
	for (int r = 0; r < 4; r++)
		for (int rx = 0; rx < 2; rx++)
			for (int f = 0; f <= 9; f++) {
				if (f == 6 || (f == 8 && !(rx && r < 2))) continue;
				test(rates[r], rx, f);
				trials++;
			}
	assert(trials == 66);
	printf("PASS %d Bluetooth stream lifetime and cleanup scenarios\n", trials);
	return 0;
}
