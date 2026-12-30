/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _KGSL_COMPAT_QTEE_SHMBRIDGE_H
#define _KGSL_COMPAT_QTEE_SHMBRIDGE_H
struct qtee_shm { phys_addr_t paddr; void *vaddr; size_t size; };
static inline bool qtee_shmbridge_is_enabled(void) { return false; }
static inline int qtee_shmbridge_allocate_shm(size_t s, struct qtee_shm *m) { return -EOPNOTSUPP; }
static inline void qtee_shmbridge_free_shm(struct qtee_shm *m) { }
#endif
