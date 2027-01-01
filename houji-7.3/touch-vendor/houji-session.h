/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef HOUJI_TOUCH_SESSION_H
#define HOUJI_TOUCH_SESSION_H

#ifndef HOUJI_SESSION_TEST
#include <linux/mm.h>
#include <linux/rwsem.h>
#include <linux/vmalloc.h>
#endif

/* The static core can outlive many panel instances. Never reuse a live ID. */
struct houji_session {
	u64 sequence;
	bool online;
};
static inline int houji_session_start(struct houji_session *s)
{
	if (s->online)
		return -EBUSY;
	if (s->sequence == ~(u64)0)
		return -EOVERFLOW;
	s->sequence++;
	s->online = true;
	return 0;
}

static inline bool houji_session_valid(const struct houji_session *s, u64 ticket)
{
	return s->online && ticket == s->sequence;
}

/* Keep both offset and count in pages. Only map the selected queue. */
static inline int houji_map_pages(struct vm_area_struct *area, void *base,
				  unsigned long capacity)
{
	unsigned long first = area->vm_pgoff;
	unsigned long count = vma_pages(area);

	if (!base)
		return -ENODEV;
	if (!count || first >= capacity || count > capacity - first)
		return -EINVAL;
	if (area->vm_flags & VM_EXEC)
		return -EACCES;
	vm_flags_clear(area, VM_MAYEXEC);
	return remap_vmalloc_range(area, base, first);
}

#ifndef HOUJI_SESSION_TEST
extern struct rw_semaphore houji_panel_rwsem;
extern struct houji_session houji_panel_session;
int houji_knock_start(void);
void houji_knock_stop(void);
int houji_map_timeline(struct vm_area_struct *vma);
void *houji_report_buffer(void);

/* mmap already holds mmap_lock. Never wait there behind a draining writer. */
static inline bool houji_enter_mapping(u64 ticket)
{
	if (!down_read_trylock(&houji_panel_rwsem))
		return false;
	if (houji_session_valid(&houji_panel_session, ticket))
		return true;
	up_read(&houji_panel_rwsem);
	return false;
}

static inline void houji_leave(void)
{
	up_read(&houji_panel_rwsem);
}
#endif
#endif
