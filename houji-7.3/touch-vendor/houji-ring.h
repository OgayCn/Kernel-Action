/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef HOUJI_RING_H
#define HOUJI_RING_H

/* Store the generation as well as the slot. Use a whole number of laps
 * so even the last ticket advances to physical slot zero. Capacities
 * on N3 are fixed at 5 or 10 slots. Keep the externally visible slot ABI.
 */
static inline u64 houji_wrap(unsigned int size)
{
	return (u64)size << 48;
}

static inline u64 houji_next(u64 ticket, unsigned int size)
{
	return ticket + 1 == houji_wrap(size) ? 0 : ticket + 1;
}

/* Both heads point at the next slot. Drop only overwritten entries. */
static inline u64 houji_oldest(u64 cursor, u64 head, unsigned int size)
{
	u64 end = houji_wrap(size);
	u64 pending = head >= cursor ? head - cursor : end - cursor + head;

	if (pending <= size)
		return cursor;
	return (head < size ? head + end : head) - size;
}

/* Multiple raw notifications and multiple threads consuming a single
 * open file must each advance the corresponding ticket exactly once.
 * The cmpxchg publishes completed stores, the acquire pairs with it.
 * This does not pin an mmap slot against later reuse by its producer.
 */
static inline void houji_publish(atomic64_t *head, unsigned int size)
{
	s64 old = atomic64_read(head);

	while (!atomic64_try_cmpxchg(head, &old, houji_next(old, size)))
		cpu_relax();
}

static inline int houji_take(atomic64_t *cursor, atomic64_t *head, unsigned int size)
{
	s64 old = atomic64_read(cursor);

	for (;;) {
		u64 ready = atomic64_read_acquire(head);
		u64 ticket = houji_oldest(old, ready, size);

		if (ticket == ready)
			return -1;
		if (atomic64_try_cmpxchg(cursor, &old, houji_next(ticket, size)))
			return ticket % size;
		cpu_relax();
	}
}

static inline bool houji_pending_data(atomic64_t *cursor, atomic64_t *head)
{
	return atomic64_read(cursor) != atomic64_read_acquire(head);
}
#endif
