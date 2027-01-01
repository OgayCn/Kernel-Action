// SPDX-License-Identifier: GPL-2.0-only
#undef NDEBUG
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint64_t u64;
typedef int64_t s64;
typedef s64 atomic64_t;
static int interfere;

static s64 atomic64_read(const atomic64_t *p) { return *p; }
static s64 atomic64_read_acquire(const atomic64_t *p) { return *p; }
static void cpu_relax(void) { }

/* Deterministically interleave another claimant at the first compare. */
static bool atomic64_try_cmpxchg(atomic64_t *p, s64 *old, s64 next)
{
	if (interfere) {
		interfere = 0;
		*p = next;
	}
	if (*p != *old) {
		*old = *p;
		return false;
	}
	*p = next;
	return true;
}

#include "houji-ring.h"

static void check(unsigned int size, u64 start, unsigned int writes)
{
	atomic64_t cursor = start, slow = start, head = start;
	unsigned int first = writes > size ? writes - size : 0;

	assert(!houji_pending_data(&cursor, &head));
	for (unsigned int i = 0; i < writes; i++) {
		houji_publish(&head, size);
		assert(houji_pending_data(&cursor, &head));
		assert(houji_take(&cursor, &head, size) == (int)((start + i) % size));
		assert(houji_take(&cursor, &head, size) == -1);
	}
	assert((u64)head == (start + writes) % houji_wrap(size));
	for (unsigned int i = first; i < writes; i++) {
		assert(houji_pending_data(&slow, &head));
		assert(houji_take(&slow, &head, size) == (int)((start + i) % size));
	}
	assert(!houji_pending_data(&slow, &head));
	assert(houji_take(&slow, &head, size) == -1);
}

int main(void)
{
	unsigned int cases = 0;

	for (unsigned int size = 5; size <= 10; size += 5) {
		atomic64_t cursor = houji_wrap(size) - 1, head = cursor;

		for (unsigned int pos = 0; pos < size; pos++) {
			for (unsigned int n = 0; n <= 4 * size; n++) {
				check(size, pos, n);
				check(size, houji_wrap(size) - size + pos, n);
				cases += 2;
			}
		}
		interfere = 1;
		houji_publish(&head, size);
		assert(!interfere && head == 1);
		interfere = 1;
		assert(houji_take(&cursor, &head, size) == 0);
		assert(!interfere && !houji_pending_data(&cursor, &head));
		houji_publish(&head, size);
		interfere = 1;
		assert(houji_take(&cursor, &head, size) == -1);
		assert(!interfere && !houji_pending_data(&cursor, &head));
	}
	printf("PASS %u two-reader ring cases plus competing access at wrap\n", cases);
	return 0;
}
