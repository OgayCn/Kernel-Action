// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
typedef uint64_t u64;
struct vm_area_struct {
	unsigned long vm_pgoff, pages, vm_flags;
};
#define VM_EXEC 1
#define VM_MAYEXEC 2
#define HOUJI_SESSION_TEST
static int attempts, result;
static unsigned long vma_pages(struct vm_area_struct *v) { return v->pages; }
static void vm_flags_clear(struct vm_area_struct *v, unsigned long flags) { v->vm_flags &= ~flags; }
static int remap_vmalloc_range(struct vm_area_struct *v, void *p, unsigned long start)
{
	assert(p && start == v->vm_pgoff && !v->vm_flags);
	attempts++;
	return result;
}
#include "houji-session.h"

int main(void)
{
	struct houji_session s = {0};
	const unsigned long sizes[] = {1, 10, 25, 45};
	int checked = 0;

	for (int i = 0; i < 65536; i++) {
		u64 last = s.sequence;

		assert(!houji_session_valid(&s, last));
		assert(!houji_session_start(&s));
		assert(houji_session_start(&s) == -EBUSY);
		assert(!houji_session_valid(&s, last));
		assert(houji_session_valid(&s, last + 1));
		s.online = false;
		assert(!houji_session_valid(&s, last + 1));
	}
	s.sequence = UINT64_MAX;
	assert(houji_session_start(&s) == -EOVERFLOW && !s.online);
	for (unsigned int k = 0; k < 4; k++)
	for (int i = -1; i <= 48; i++)
	for (int j = -1; j <= 48; j++)
	for (unsigned flags = 0; flags < 4; flags++)
	for (int fail = 0; fail < 2; fail++) {
		struct vm_area_struct v = {i, j, flags};
		int before = attempts;
		bool inside = i >= 0 && j > 0 && (unsigned long)(i + j) <= sizes[k];
		int expect;

		assert(houji_map_pages(&v, NULL, sizes[k]) == -ENODEV);
		result = fail ? -ENOMEM : 0;
		expect = !inside ? -EINVAL : flags & VM_EXEC ? -EACCES : result;
		assert(houji_map_pages(&v, &s, sizes[k]) == expect);
		assert(attempts == before + (inside && !(flags & VM_EXEC)));
		checked++;
	}
	printf("PASS 65536 panel epochs, exhaustion and %d synthetic page ranges\n", checked);
	return 0;
}
