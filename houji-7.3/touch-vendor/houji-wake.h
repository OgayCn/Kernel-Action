/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef HOUJI_TOUCH_WAKE_H
#define HOUJI_TOUCH_WAKE_H

/* Caller serializes wake votes with teardown. IRQ delivery is a separate vote. */
static inline int houji_wake_vote(bool *owned, int irq, bool enable)
{
	int ret;

	if (READ_ONCE(*owned) == enable)
		return 0;
	if (irq <= 0)
		return -ENODEV;
	ret = enable ? enable_irq_wake(irq) : disable_irq_wake(irq);
	if (!ret)
		WRITE_ONCE(*owned, enable);
	return ret;
}
#endif
