// SPDX-License-Identifier: GPL-2.0-only
/* No hardware access. SPI replies, touch data and MT sink are all synthetic. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef unsigned long long u64;
typedef int irqreturn_t;
#define hweight32(x) __builtin_popcount(x)
#include "counts.inc"
enum { IRQ_HANDLED = 1, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, MT_TOOL_FINGER };
#define BIT(n) (1U << (n))
#define msleep(ms) ((void)0)
#define usleep_range(a, b) ((void)0)
#define ktime_get_ns() UINT64_C(5000000)
#define mutex_lock(p) do { assert(!*(p)); *(p) = true; } while (0)
#define mutex_unlock(p) do { assert(*(p)); *(p) = false; } while (0)
#define wake_up_interruptible(w) ((void)0)
#define dev_err_probe(d, rc, ...) ((void)(d), (rc))
#define dev_err(...) ((void)0)
#define dev_info(d, fmt, ...) do { \
	char text[192]; \
	snprintf(text, sizeof(text), fmt, ##__VA_ARGS__); \
	trace(text); \
} while (0)

struct device { int id; };
struct spi_device { struct device dev; };
struct input_dev {
	unsigned int slot, seen, active, selects, states, axes, mt_sync, syn;
	int x[10], y[10];
};
struct houji_tcm_probe {
	struct spi_device *spi;
	struct input_dev *input;
	u8 tx[4096], rx[4096], raw[4096];
	u16 max_x, max_y, max_objects, max_write, raw_len;
	unsigned int reports, frames, raw_sequence;
	uint64_t raw_timestamp;
	struct houji_tcm_counts counts;
	u32 counted_slots;
	bool raw_lock;
};
struct seq_file { struct houji_tcm_probe *private; char line[512]; };
#define seq_printf(s, ...) do { \
	assert(!(s)->private->raw_lock); \
	int n = snprintf((s)->line, sizeof((s)->line), __VA_ARGS__); \
	assert(n > 0 && (size_t)n < sizeof((s)->line)); \
} while (0)
static unsigned int command, irq_logs, frame_logs, enqueued, recoveries;
static unsigned int image_logs;
static void trace(const char *fmt)
{
	if (strstr(fmt, "Houji TCM image:")) {
		assert(!strcmp(fmt, "Houji TCM image: rows=17 cols=39 hybrid=1 max-payload=2048\n"));
		image_logs++;
	}
	if (strstr(fmt, "TCM interrupt report"))
		irq_logs++;
	if (strstr(fmt, "TCM input frame"))
		frame_logs++;
}
static u16 get_unaligned_le16(const u8 *p) { return p[0] | (p[1] << 8); }
static void put_unaligned_le16(u16 v, u8 *p) { p[0] = v; p[1] = v >> 8; }

/* Each simulated transfer reads either a header, or a complete continuation. */
struct packet { u8 code; u16 length; u8 bytes[1564]; };
static struct packet queue[8];
static unsigned int head, tail;
static bool need_body, corrupt_tail;
static u8 *reply(u8 code, u16 length)
{
	assert(tail - head < 8 && length <= sizeof(queue[0].bytes));
	struct packet *p = &queue[tail++ % 8];
	*p = (struct packet){code, length, {0}};
	return p->bytes;
}
static int houji_tcm_read(struct houji_tcm_probe *t, size_t n)
{
	assert(head < tail);
	struct packet *p = &queue[head % 8];
	t->rx[0] = 0xa5;
	if (!need_body) {
		assert(n == 4);
		t->rx[1] = p->code;
		put_unaligned_le16(p->length, t->rx + 2);
		need_body = p->length != 0;
	} else {
		assert(n == p->length + 3);
		t->rx[1] = 3;
		memcpy(t->rx + 2, p->bytes, p->length);
		t->rx[n - 1] = corrupt_tail ? 0 : 0x5a;
		need_body = false;
	}
	if (!need_body)
		head++;
	return 0;
}
static int houji_tcm_write(struct houji_tcm_probe *t, size_t n)
{
	static const u8 expected[][4] = {
		{6, 1, 0, 0xc0}, {0x20, 0, 0}, {6, 1, 0, 0x11},
		{0x25, 0, 0}, {5, 1, 0, 0x11},
	};
	assert(command < 5 && n == 3 + expected[command][1]);
	assert(!memcmp(t->tx, expected[command], n));
	command++;
	return 0;
}
static void houji_stream_enqueue(struct houji_tcm_probe *t)
{
	assert(t->raw_lock && (t->raw_len == 1564 || t->raw_len == 8) && t->raw_timestamp);
	assert(!memcmp(t->raw, queue[(head - 1) % 8].bytes, t->raw_len));
	enqueued++;
}
static void houji_tcm_schedule_recovery(struct houji_tcm_probe *t, int error, bool sync)
{
	assert(error == -EPROTO && !sync && !t->raw_lock);
	recoveries++;
}
static void input_mt_slot(struct input_dev *d, unsigned int slot)
{
	assert(slot < 10 && d->selects == d->states);
	d->slot = slot;
	d->selects++;
}
static bool input_mt_report_slot_state(struct input_dev *d, unsigned int tool, bool active)
{
	assert(d->selects == d->states + 1 && tool == MT_TOOL_FINGER);
	d->states++;
	d->seen |= BIT(d->slot);
	if (active)
		d->active |= BIT(d->slot);
	else
		d->active &= ~BIT(d->slot);
	return active;
}
static void input_report_abs(struct input_dev *d, int axis, int value)
{
	assert(d->seen & d->active & BIT(d->slot));
	assert(axis == (d->axes % 2 ? ABS_MT_POSITION_Y : ABS_MT_POSITION_X));
	(axis == ABS_MT_POSITION_X ? d->x : d->y)[d->slot] = value;
	d->axes++;
}
static void input_mt_sync_frame(struct input_dev *d)
{
	assert(d->syn == d->mt_sync && d->selects == d->states);
	d->active &= d->seen; /* model INPUT_MT_DROP_UNUSED */
	d->seen = 0;
	d->mt_sync++;
}
static void input_sync(struct input_dev *d)
{
	assert(d->mt_sync == d->syn + 1);
	d->syn++;
}

#include "report.inc"

static void dispatch(struct houji_tcm_probe *t)
{
	assert(houji_tcm_irq(183, t) == IRQ_HANDLED);
	assert(head == tail && !need_body);
}
static u8 *frame(unsigned int n)
{
	u8 *f = reply(0x11, 18 + 9 * n);
	f[17] = n;
	return f + 18;
}
static void object(u8 *p, unsigned int slot, unsigned int type, u16 x, u16 y)
{
	p[0] = slot | (type << 4);
	put_unaligned_le16(x, p + 1);
	put_unaligned_le16(y, p + 3);
	memset(p + 5, 0xab, 4); /* ignored Z/width bytes */
}
static void reject(struct houji_tcm_probe *t)
{
	struct input_dev before = *t->input;
	unsigned int count = t->frames, r = recoveries;
	dispatch(t);
	assert(t->frames == count && recoveries == r + 1);
	assert(t->input->selects == before.selects && t->input->axes == before.axes);
	assert(t->input->syn == before.syn + 1 && !t->input->active);
}
int main(int argc, char **argv)
{
	u16 app_len = argc == 1 ? 46 : !strcmp(argv[1], "short") ? 38 : 45;
	struct spi_device spi = {0};
	struct input_dev d = {0};
	struct houji_tcm_probe t = {.input = &d, .spi = &spi, .max_write = 1024};
	u16 len;
	/* B25 response sequence. Only lengths and metadata mirror the log. */
	reply(1, 0);
	reply(0xc0, 1564);
	u8 *app = reply(1, app_len);
	put_unaligned_le16(128, app + 12);
	/* Synthetic optional metadata, independent of the real sensor geometry. */
	put_unaligned_le16(2048, app + 14);
	put_unaligned_le16(17, app + 40);
	put_unaligned_le16(39, app + 42);
	put_unaligned_le16(1, app + 44);
	put_unaligned_le16(1199, app + 32);
	put_unaligned_le16(2669, app + 34);
	put_unaligned_le16(10, app + 36);
	reply(1, 0);
	memcpy(reply(1, 128), houji_tcm_format, sizeof(houji_tcm_format));
	reply(1, 0);
	assert(!houji_tcm_configure(&t));
	assert(image_logs == (app_len >= 46));
	assert(!houji_tcm_command(&t, 5, &houji_touch_report, 1, &len));
	assert(t.max_objects == 10 && t.max_x == 1199 && t.max_y == 2669);
	assert(command == 5 && head == tail && !enqueued && !t.frames && !d.syn);
	for (int i = 0; i < 6; ++i) {
		memset(reply(0xc0, 1564), i + 1, 1564);
		dispatch(&t);
	}
	assert(t.reports == 6 && irq_logs == 6 && !frame_logs && t.raw_sequence == 6);
	assert(!d.syn && !d.selects && !t.frames && !recoveries && enqueued == 6);
	u8 *p = frame(2);
	object(p, 9, 1, 1199, 0);
	object(p + 9, 0, 2, 0, 2669);
	dispatch(&t);
	assert(d.active == (BIT(9) | BIT(0)) && d.x[9] == 1199 && d.y[9] == 0);
	assert(d.x[0] == 0 && d.y[0] == 2669 && d.axes == 4 && d.syn == 1);
	assert(frame_logs == 1 && irq_logs == 6 && t.frames == 1);
	reply(0xc0, 1564);
	dispatch(&t);
	assert(d.syn == 1 && enqueued == 7 && d.active == (BIT(9) | BIT(0)));
	object(frame(1), 9, 1, 515, 1797);
	dispatch(&t);
	assert(d.active == BIT(9) && d.x[9] == 515 && d.y[9] == 1797);
	object(frame(1), 9, 0, 0, 0);
	dispatch(&t);
	assert(!d.active && d.axes == 6);
	p = frame(10);
	for (int i = 0; i < 10; ++i)
		object(p + 9 * i, i, 1, 100 + i, 200 + i);
	dispatch(&t);
	assert(d.active == 0x3ff && d.axes == 26 && d.syn == 4);
	frame(0);
	dispatch(&t);
	assert(!d.active && d.syn == 5);
	for (int i = 0; i < 2; ++i) {
		object(frame(1), 4, 1, 900, 1070);
		dispatch(&t);
	}
	assert(d.active == BIT(4) && d.syn == 7 && t.frames == 7 && frame_logs == 6);
	assert(!recoveries && irq_logs == 6 && enqueued == 7);
	/* Each case models one rejected frame, with recovery itself stubbed. */
	p = frame(2);
	object(p, 0, 1, 50, 100);
	object(p + 9, 0, 1, 100, 200);
	reject(&t);
	object(frame(1), 10, 1, 1, 2);
	reject(&t);
	object(frame(1), 9, 1, 1200, 2);
	reject(&t);
	object(frame(1), 9, 1, 1, 2670);
	reject(&t);
	reply(0x11, 17);
	reject(&t);
	reply(0x11, 26)[17] = 1;
	reject(&t);
	frame(11);
	reject(&t);
	assert(recoveries == 7 && t.frames == 7 && d.syn == 14 && t.raw_sequence == 7);
	puts("PASS synthetic SPI/MT: configuration, 7 raw, 7 coordinate frames, 7 rejections");
	reply(0x10, 0);
	dispatch(&t);
	reply(0xc0, 8);
	dispatch(&t);
	corrupt_tail = true;
	frame(0);
	reject(&t);
	/* One bad continuation never reaches the native parser. The first
	 * rejected native frame above cleared one previously active slot.
	 */
	struct seq_file out = { .private = &t };
	for (int i = 0; i < 2; i++) {
		assert(!houji_tcm_counts_show(&out, NULL));
		assert(!strcmp(out.line, "irq=24 c0=8 c0_1564=7 native_11=14 other=1 "
			       "message_errors=1 parse_errors=7 empty=1 inactive=1 "
			       "active=5 multi=2 pressed=13 released=12 forced=1\n"));
	}
	assert(!t.raw_lock && !t.counted_slots && recoveries == 8);
	puts("PASS: read-only IRQ totals, malformed messages and forced releases");
	return 0;
}
