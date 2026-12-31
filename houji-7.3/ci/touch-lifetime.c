// SPDX-License-Identifier: GPL-2.0-only
/* Replay only the interrupt, power-management and retry lifecycle. */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint16_t u16;
struct device { int unused; };
struct spi_device { struct device dev; };
struct input_dev { const char *name; struct { int bustype; } id; };
struct miscdevice { int mode, minor; const char *name; void *fops, *parent; };
struct dentry { int files; };
struct work_struct { int unused; };
struct delayed_work { struct work_struct work; bool queued, disabled; };
struct houji_tcm_probe {
	struct spi_device *spi;
	struct input_dev *input;
	struct miscdevice stream_device;
	bool raw_lock, stream_dead;
	int stream_error, irq_number;
	struct delayed_work recover_work;
	unsigned long recovering;
	unsigned int recover_attempts, recoveries;
};

static struct spi_device spi;
static struct input_dev input;
static struct houji_tcm_probe tcm;
static struct dentry directory;
static int houji_stream_fops;
static const unsigned char houji_touch_report = 0x11;
static bool live, debug, owned, armed, removing, first_error, last_error, running;
static int depth, mapped, reset_rc;
static unsigned int delay_ms;
enum failure { NONE, MISC, STREAM_ACTION, IRQ, WORK_ACTION, NO_DEBUG, DEBUG_ACTION, NO_COUNTERS };
static enum failure fail;
typedef void (*cleanup_fn)(void *);
static struct { cleanup_fn fn; void *data; } stack[4];
static int count;
static void houji_stream_unregister(void *);
static void houji_tcm_cancel_recovery(void *);
static void houji_tcm_debug_remove(void *);
static void houji_tcm_schedule_recovery(struct houji_tcm_probe *, int, bool);
static void houji_tcm_recover(struct work_struct *);

#define BUS_SPI 1
#define MISC_DYNAMIC_MINOR 255
#define IRQF_NO_AUTOEN 4
#define IRQF_ONESHOT 2
#define IRQF_TRIGGER_LOW 1
#define mutex_lock(m) do { assert(!*(m)); *(m) = true; } while (0)
#define mutex_unlock(m) do { assert(*(m)); *(m) = false; } while (0)
#define wake_up_interruptible(w) ((void)0)
#define dev_err_probe(d, e, ...) (e)
#define dev_err_ratelimited(...) ((void)0)
#define dev_info(...) ((void)0)
#define dev_get_drvdata(dev) (&tcm)
#define devm_input_allocate_device(dev) (&input)
#define input_set_abs_params(...) ((void)0)
#define input_mt_init_slots(...) 0
#define input_register_device(d) 0
#define houji_tcm_identify(t) reset_rc
#define houji_tcm_configure(t) 0
#define houji_tcm_command(t, op, report, n, len) \
	(assert((report) == &houji_touch_report), *(len) = 0, 0)
#define gpiod_to_irq(d) mapped
#define IS_ERR_OR_NULL(p) (!(p) || (uintptr_t)(p) >= (uintptr_t)-4095)
#define container_of(p, type, member) ((type *)((char *)(p) - offsetof(type, member)))
#define to_delayed_work(w) container_of(w, struct delayed_work, work)
#define min(a, b) ((a) < (b) ? (a) : (b))
#define test_and_set_bit(i, p) __atomic_exchange_n(p, 1, __ATOMIC_SEQ_CST)
#define test_and_clear_bit(i, p) __atomic_exchange_n(p, 0, __ATOMIC_SEQ_CST)
#define clear_bit(i, p) (*(p) = 0)
#define msecs_to_jiffies(ms) (ms)
#define queue_delayed_work(wq, w, ms) queue(w, ms)
#define devm_request_threaded_irq(d, n, hard, thread, flags, name, t) request(n, flags, t)
#define debugfs_create_file(n, m, d, t, f) add_file(n, m, d)
#define debugfs_create_u32(n, m, d, p) add_file(n, m, d)

static bool queue(struct delayed_work *w, unsigned int ms)
{
	assert(owned && armed && depth > 0 && !w->queued && tcm.recovering);
	if (w->disabled)
		return false;
	delay_ms = ms;
	w->queued = true;
	return true;
}
static void run_work(void)
{
	struct delayed_work *w = &tcm.recover_work;
	assert(w->queued && !w->disabled);
	w->queued = false;
	houji_tcm_recover(&w->work);
}
static void disable_delayed_work_sync(struct delayed_work *w)
{
	assert(removing && !debug && owned && depth > 0 && !w->disabled);
	w->disabled = true;
	w->queued = false;
	/* Complete a worker already executing as disable begins. */
	if (running)
		houji_tcm_recover(&w->work);
}
static void synchronize_irq(int irq)
{
	assert(owned && irq == mapped && depth > 0);
}
static void disable_irq_nosync(int irq)
{
	assert(owned && irq == mapped && armed);
	depth++;
}
static void disable_irq(int irq)
{
	disable_irq_nosync(irq);
	if (removing && last_error) {
		/* An outstanding threaded IRQ queues recovery before returning. */
		last_error = false;
		houji_tcm_schedule_recovery(&tcm, -EIO, false);
	}
	synchronize_irq(irq);
}
static void enable_irq(int irq)
{
	assert(owned && armed && irq == mapped && tcm.irq_number == irq && depth > 0);
	depth--;
	if (removing)
		assert(depth > 0);
	if (first_error && !depth) {
		first_error = false;
		houji_tcm_schedule_recovery(&tcm, -EIO, false);
	}
}

static void push(cleanup_fn fn, void *data)
{
	assert(count < 4);
	stack[count].fn = fn;
	stack[count++].data = data;
}
static int devm_add_action(struct device *dev, cleanup_fn fn, void *data)
{
	if ((fn == houji_stream_unregister && fail == STREAM_ACTION) ||
	    (fn == houji_tcm_debug_remove && fail == DEBUG_ACTION))
		return -ENOMEM;
	if (fn == houji_tcm_cancel_recovery) {
		assert(owned && depth == 1);
		if (fail == WORK_ACTION)
			return -ENOMEM;
		armed = true;
	}
	push(fn, data);
	return 0;
}
static int devm_add_action_or_reset(struct device *dev, cleanup_fn fn, void *data)
{
	int rc = devm_add_action(dev, fn, data);
	if (rc)
		fn(data);
	return rc;
}
static void free_line(void *data)
{
	assert(owned && !debug && !tcm.recovering && depth == 1);
	assert(!tcm.recover_work.queued && (!armed || tcm.recover_work.disabled));
	owned = false;
}
static int request(int irq, int flags, void *data)
{
	assert(irq > 0 && irq == mapped && live);
	assert(flags == (IRQF_ONESHOT | IRQF_TRIGGER_LOW | IRQF_NO_AUTOEN));
	if (fail == IRQ)
		return -EBUSY;
	owned = true;
	depth = 1;
	push(free_line, data);
	return 0;
}
static int misc_register(struct miscdevice *m)
{
	if (fail == MISC)
		return -EBUSY;
	live = true;
	return 0;
}
static void misc_deregister(struct miscdevice *m)
{
	assert(live && !owned && tcm.stream_dead);
	live = false;
}
static struct dentry *debugfs_create_dir(const char *name, void *parent)
{
	assert(armed && owned);
	if (fail == NO_DEBUG)
		return (struct dentry *)(intptr_t)-ENODEV;
	debug = true;
	return &directory;
}
static void add_file(const char *name, unsigned int mode, struct dentry *d)
{
	static const char * const names[] = { "raw_frame", "recover", "recoveries", "counters" };
	assert(debug && d == &directory && stack[count - 1].fn == houji_tcm_debug_remove);
	assert(d->files < 4 && !strcmp(names[d->files], name));
	assert(mode == (d->files == 1 ? 0200 : 0400));
	if (fail == NO_COUNTERS && d->files == 3)
		return;
	d->files++;
}
static void debugfs_remove_recursive(void *d)
{
	assert(debug && armed && owned && !tcm.recover_work.disabled);
	debug = false;
}

#include "lifetime.inc"

static void setup(enum failure f, int irq, bool immediate, int expected)
{
	assert(!count && !live && !debug && !owned);
	tcm = (struct houji_tcm_probe){ .spi = &spi };
	depth = reset_rc = directory.files = 0;
	armed = removing = running = last_error = false;
	fail = f;
	mapped = irq;
	first_error = immediate;
	assert(houji_tcm_setup_input(&tcm) == expected);
	if (!expected) {
		assert(armed && owned && live && depth == immediate);
		assert(debug == (f != NO_DEBUG && f != DEBUG_ACTION));
		assert(directory.files == (f == NO_COUNTERS ? 3 : debug ? 4 : 0));
	}
}
static void release(void)
{
	removing = true;
	while (count) {
		count--;
		stack[count].fn(stack[count].data);
	}
	assert(!live && !debug && !owned && !tcm.recover_work.queued);
}
int main(void)
{
	setup(NONE, 0, false, -EINVAL);
	release();
	setup(NONE, -EAGAIN, false, -EAGAIN);
	release();
	for (int f = MISC; f <= WORK_ACTION; f++) {
		setup(f, 183, false, f == MISC || f == IRQ ? -EBUSY : -ENOMEM);
		release();
	}
	for (int f = NO_DEBUG; f <= NO_COUNTERS; f++) {
		setup(f, 183, false, 0);
		assert(!houji_tcm_suspend(&spi.dev) && depth == 1);
		assert(!houji_tcm_resume(&spi.dev) && !depth);
		release();
	}
	setup(NONE, 183, true, 0);
	assert(tcm.recovering && tcm.recover_work.queued && !delay_ms);
	houji_tcm_schedule_recovery(&tcm, -EIO, true);
	assert(depth == 1);
	reset_rc = -EIO;
	run_work();
	assert(tcm.recover_work.queued && delay_ms == 100 && depth == 1);
	assert(!houji_tcm_suspend(&spi.dev) && depth == 2);
	assert(!houji_tcm_resume(&spi.dev) && depth == 1);
	reset_rc = 0;
	run_work();
	assert(!tcm.recovering && tcm.recoveries == 1 && !depth);
	release();

	setup(NONE, 183, false, 0);
	last_error = true;
	release();
	assert(!last_error);
	setup(NONE, 183, false, 0);
	houji_tcm_schedule_recovery(&tcm, -EIO, true);
	reset_rc = -EIO;
	run_work();
	release();
	for (int i = 0; i < 2; i++) {
		setup(NONE, 183, true, 0);
		running = true;
		reset_rc = i ? -EIO : 0;
		release();
		assert(tcm.recoveries == !i);
	}
	puts("PASS: touch IRQ install, optional debugfs, suspend, retry and removal races");
	return 0;
}
