// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, v) ((x) = (v))
static int votes, attempts, error;
static int change(int irq, int delta)
{
	assert(irq == 37);
	attempts++;
	if (!error)
		votes += delta;
	return error;
}
static int enable_irq_wake(int irq) { return change(irq, 1); }
static int disable_irq_wake(int irq) { return change(irq, -1); }
#include "houji-wake.h"

int main(void)
{
	for (unsigned int seq = 0; seq < 65536; seq++) {
		bool owned = false;

		votes = 1; /* Keep the other consumer's vote. */
		for (int i = 0; i < 16; i += 2) {
			bool target = (seq >> i) & 1;
			bool before = owned;
			int n = attempts;

			error = (seq >> (i + 1)) & 1 ? -EIO : 0;
			assert(houji_wake_vote(&owned, 0, !before) == -ENODEV);
			assert(houji_wake_vote(&owned, 37, target) == (before == target ? 0 : error));
			assert(attempts == n + (before != target));
			assert(owned == (error ? before : target));
			assert(votes == 1 + owned);
		}
		error = 0;
		assert(!houji_wake_vote(&owned, 37, false));
		assert(!owned && votes == 1);
	}
	puts("PASS 65536 wake sequences, repeated requests, deferred IRQ, error and retry");
	return 0;
}
