// SPDX-License-Identifier: GPL-2.0-only
/* Host-only message source and input sink. No SPI, input or debugfs devices. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
typedef SRWLOCK test_mutex;
#define LOCK_INIT SRWLOCK_INIT
#define yield_thread() SwitchToThread()
#else
#include <pthread.h>
#include <sched.h>
typedef pthread_mutex_t test_mutex;
#define LOCK_INIT PTHREAD_MUTEX_INITIALIZER
#define yield_thread() sched_yield()
#endif

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef unsigned long long u64;
typedef int irqreturn_t;
#include "counts.inc"

enum { IRQ_HANDLED = 1, ROUNDS = 4096, STEPS = 9, TOTAL = ROUNDS * STEPS };
struct houji_tcm_probe {
	struct houji_tcm_counts counts;
	test_mutex raw_lock;
	u32 counted_slots, frames, reports, raw_sequence, step, recoveries;
	u16 max_x, max_y, max_objects, raw_len;
	u64 raw_timestamp;
	u8 raw[1564], rx[1567];
};
struct seq_file { struct houji_tcm_probe *private; char line[512]; };
static _Thread_local bool holding;
static _Thread_local unsigned int acquisitions;
static unsigned int ready, checkpoint;

static void mutex_lock(test_mutex *m)
{
	assert(!holding);
#ifdef _WIN32
	AcquireSRWLockExclusive(m);
#else
	assert(!pthread_mutex_lock(m));
#endif
	holding = true;
	acquisitions++;
}
static void mutex_unlock(test_mutex *m)
{
	assert(holding);
	holding = false;
#ifdef _WIN32
	ReleaseSRWLockExclusive(m);
#else
	assert(!pthread_mutex_unlock(m));
#endif
}

#define BIT(n) (1U << (n))
#define hweight32(v) __builtin_popcount(v)
#define ktime_get_ns() UINT64_C(1)
#define dev_info(...) ((void)0)
#define dev_err(...) ((void)0)
#define input_mt_slot(...) assert(!holding)
#define input_mt_report_slot_state(...) assert(!holding)
#define input_report_abs(...) assert(!holding)
#define input_mt_sync_frame(...) assert(!holding)
#define input_sync(...) assert(!holding)
#define houji_stream_enqueue(t) assert(holding)
#define wake_up_interruptible(w) assert(!holding)
#define seq_printf(s, ...) do { \
	assert(!holding); \
	int n = snprintf((s)->line, sizeof((s)->line), __VA_ARGS__); \
	assert(n > 0 && (size_t)n < sizeof((s)->line)); \
} while (0)

static u16 get_unaligned_le16(const u8 *p) { return p[0] | (p[1] << 8); }
static void houji_tcm_schedule_recovery(struct houji_tcm_probe *t, int error, bool sync)
{
	assert(!holding && error == -EPROTO && !sync);
	t->recoveries++;
}

static int houji_tcm_message(struct houji_tcm_probe *t, u8 *code, u16 *len)
{
	u8 *payload = t->rx + 2;

	assert(!holding);
	*code = 0x11;
	switch (t->step) {
	case 0: *code = 0xc0; *len = 1564; return 0;
	case 1: /* First contact. */
	case 2: /* Replace with another slot without changing the count. */
	case 5: /* New contact after recovery. */
		*len = 27;
		payload[17] = 1;
		payload[18] = t->step == 2 ? 0x15 : 0x12;
		return 0;
	case 3:
		*len = 36;
		payload[17] = 2;
		payload[18] = 0x15;
		payload[27] = 0x22;
		return 0;
	case 4: *len = 17; return 0; /* Parser rejection clears both slots. */
	case 6: *len = 18; payload[17] = 0; return 0;
	case 7: *code = 0x10; *len = 0; return 0;
	default: return -EPROTO; /* Incomplete message cannot count as native. */
	}
}

#include "snapshots.inc"

/* Compute all expected totals from the observed prefix length alone.
 * A mix of fields from different IRQs must fail even when totals balance.
 */
static u64 check_snapshot(struct houji_tcm_probe *t)
{
	struct seq_file out = { .private = t };
	struct houji_tcm_counts c;
	unsigned int before = acquisitions;
	int end = -1;

	assert(!houji_tcm_counts_show(&out, NULL));
	assert(!holding && acquisitions == before + 1);
	assert(sscanf(out.line, "irq=%llu c0=%llu c0_1564=%llu native_11=%llu other=%llu "
		      "message_errors=%llu parse_errors=%llu empty=%llu inactive=%llu "
		      "active=%llu multi=%llu pressed=%llu released=%llu forced=%llu%n",
		      &c.irq, &c.c0, &c.c0_1564, &c.native, &c.other, &c.message_errors,
		      &c.parse_errors, &c.empty, &c.inactive, &c.active, &c.multi, &c.pressed,
		      &c.released, &c.forced, &end) == 14);
	assert(end > 0 && !strcmp(out.line + end, "\n") && c.irq <= TOTAL);
	u64 n = c.irq / STEPS, s = c.irq % STEPS;
	assert(c.c0 == n + (s >= 1) && c.c0 == c.c0_1564);
	assert(c.other == n + (s >= 8) && c.message_errors == n);
	assert(c.native == c.irq - c.other - c.message_errors - c.c0);
	assert(c.parse_errors == n + (s >= 5) && c.empty == n + (s >= 7) && !c.inactive);
	assert(c.active == 4*n + (s >= 2) + (s >= 3) + (s >= 4) + (s >= 6));
	assert(c.multi == n + (s >= 4) && c.pressed == c.active);
	assert(c.released == 2*n + (s >= 3) + (s >= 7));
	assert(c.forced == 2*(n + (s >= 5)));
	return c.irq;
}

#ifdef _WIN32
static DWORD WINAPI reader(LPVOID arg)
#else
static void *reader(void *arg)
#endif
{
	u64 previous = 0;

	assert(!check_snapshot(arg));
	__atomic_store_n(&ready, 1, __ATOMIC_RELEASE);
	while (previous != TOTAL) {
		u64 seen = check_snapshot(arg);
		assert(seen >= previous);
		if (seen <= STEPS || seen == TOTAL / 2)
			__atomic_store_n(&checkpoint, (unsigned int)seen, __ATOMIC_RELEASE);
		previous = seen;
	}
	return 0;
}

int main(void)
{
	struct houji_tcm_probe t = {
		.raw_lock = LOCK_INIT, .max_objects = 10, .max_x = 1199, .max_y = 2669
	};
#ifdef _WIN32
	HANDLE h = CreateThread(NULL, 0, reader, &t, 0, NULL);
	assert(h);
#else
	pthread_t h;
	assert(!pthread_create(&h, NULL, reader, &t));
#endif
	while (!__atomic_load_n(&ready, __ATOMIC_ACQUIRE))
		yield_thread();
	for (unsigned int i = 0; i < TOTAL; i++) {
		t.step = i % STEPS;
		assert(houji_tcm_irq(183, &t) == IRQ_HANDLED);
		assert(!holding && acquisitions == i + 1);
		/* Cover every state in the first cycle even on a single-core runner. */
		if (i < STEPS || i + 1 == TOTAL / 2)
			while (__atomic_load_n(&checkpoint, __ATOMIC_ACQUIRE) != i + 1)
				yield_thread();
	}
#ifdef _WIN32
	assert(WaitForSingleObject(h, 5000) == WAIT_OBJECT_0);
	CloseHandle(h);
#else
	assert(!pthread_join(h, NULL));
#endif
	assert(check_snapshot(&t) == TOTAL && !t.counted_slots && t.recoveries == ROUNDS * 2);
#ifndef _WIN32
	assert(!pthread_mutex_destroy(&t.raw_lock));
#endif
	printf("PASS: %u synthetic IRQs, coherent snapshots and separate forced releases\n", (unsigned)TOTAL);
	return 0;
}
