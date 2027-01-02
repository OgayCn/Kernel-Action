#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host-only synthetic pool lifetime and alignment tests for the staged consumer."""
from pathlib import Path
import runpy

here = Path(__file__).resolve().parent
run = runpy.run_path(str(here/"test-service-result.py"))["run"]
query = runpy.run_path(str(here/"service-pool.py"))["query"]
pool = (here/"service-pool.c").read_text()
code = pool[pool.index("#define HOUJI_POOL_SIZE"):pool.index("module_init(")]
pre = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define __init
#define __exit
#define IS_ENABLED(x) (x)
#define READ_ONCE(x) (x)
#define EXPORT_SYMBOL_GPL(x)
#define SZ_512K (512ul << 10)
#define PAGE_ALIGN(n) (((n) + 4095ul) & ~4095ul)
#define PAGE_ALIGNED(n) (!((uintptr_t)(n) & 4095ul))
#define IS_ERR(p) ((p) == (void *)-1)
#define PTR_ERR(p) (-ENOMEM)
#define IS_ERR_OR_NULL(p) (IS_ERR(p) || !(p))
#define GFP_KERNEL 17
#define QCOM_TZMEM_POLICY_STATIC 22
#define THIS_MODULE 0
typedef uintptr_t phys_addr_t;
struct qtee_shm { phys_addr_t paddr; void *vaddr; size_t size; };
struct qcom_tzmem_pool_config { size_t initial_size, policy, max_size; };
struct qcom_tzmem_pool { int live; };
static struct qcom_tzmem_pool fixture;
static bool scm, qcom_tzmem_using_shm_bridge;
static int err, count, ref, requests;
static _Alignas(4096) unsigned char bytes[SZ_512K];
static int qcom_scm_is_available(void) { return scm; }
static struct qcom_tzmem_pool *qcom_tzmem_pool_new(const struct qcom_tzmem_pool_config *cfg)
{
    assert(cfg->initial_size == SZ_512K && cfg->max_size == SZ_512K &&
           cfg->policy == QCOM_TZMEM_POLICY_STATIC && !fixture.live);
    requests++;
    if (err == 1) return (void *)-1;
    fixture.live = 1;
    return &fixture;
}
static void qcom_tzmem_pool_free(struct qcom_tzmem_pool *p)
{
    assert(p == &fixture && p->live && !count && !ref);
    p->live = 0;
}
static bool try_module_get(int ignored)
{
    if (err == 2) return false;
    ref++;
    return true;
}
static void module_put(int ignored) { assert(ref-- > 0); }
static void *qcom_tzmem_alloc(struct qcom_tzmem_pool *p, size_t size, int flags)
{
    assert(p == &fixture && p->live && size <= sizeof(bytes) && size && PAGE_ALIGNED(size));
    assert(flags == GFP_KERNEL && ref > count);
    if (count || err == 3) return NULL;
    ++count;
    memset(bytes, 0x71, size);
    return bytes + (err == 4);
}
static void qcom_tzmem_free(void *p)
{
    assert(p == bytes + (err == 4) && count == 1);
    --count;
}
static phys_addr_t qcom_tzmem_to_phys(void *ptr)
{
    assert(count && ptr == bytes + (err == 4));
    return err == 5 ? 0 : 4096 + (err == 6);
}
static void memzero_explicit(void *p, size_t n) { memset(p, 0, n); }
"""
tests = r"""
int main(void)
{
    struct qtee_shm a = {0}, b = {0};
    assert(houji_pool_start() == -ENODEV && !requests);
    scm = true;
    assert(houji_pool_start() == -EOPNOTSUPP && !requests);
    assert(qtee_shmbridge_allocate_shm(1, &a) == -ENODEV);
    qcom_tzmem_using_shm_bridge = true;
    if (!CONFIG_QCOM_TZMEM_MODE_SHMBRIDGE) {
        assert(houji_pool_start() == -EOPNOTSUPP && !requests);
        puts("PASS GENERIC pool refused");
        return 0;
    }
    err = 1;
    assert(houji_pool_start() == -ENOMEM && !messages);
    err = 0;
    assert(!houji_pool_start() && requests == 2);
    assert(qtee_shmbridge_allocate_shm(0, &a) == -EINVAL);
    assert(qtee_shmbridge_allocate_shm(1, NULL) == -EINVAL);
    assert(qtee_shmbridge_allocate_shm(SIZE_MAX, &a) == -E2BIG);
    assert(qtee_shmbridge_allocate_shm(SZ_512K + 1, &a) == -E2BIG);
    for (err = 2; err <= 6; ++err) {
        int rc = qtee_shmbridge_allocate_shm(512, &a);
        assert(rc == (err == 2 ? -ENODEV : err == 3 ? -ENOMEM : -EIO));
        assert(!a.vaddr && !ref && !count);
    }
    err = 0;
    for (size_t i = 1; i <= 128; i++)
    for (size_t j = 0; j < 2; j++) {
        size_t n = i * 4096;
        assert(!qtee_shmbridge_allocate_shm(n - j * 4095, &a));
        assert(a.vaddr == bytes && a.size == n && a.paddr == 4096 && ref == 1 && count == 1);
        for (size_t k = 0; k < n; ++k) assert(!bytes[k]);
        assert(qtee_shmbridge_allocate_shm(1, &b) == -ENOMEM && !b.vaddr && ref == 1);
        memset(a.vaddr, 0x42, n);
        qtee_shmbridge_free_shm(&a);
        assert(!a.size && !a.vaddr && !a.paddr && !ref && !count);
        for (size_t k = 0; k < n; ++k) assert(!bytes[k]);
        qtee_shmbridge_free_shm(&a);
        qtee_shmbridge_free_shm(NULL);
    }
    houji_pool_stop();
    assert(!fixture.live && !messages);
    puts("PASS SHMBRIDGE status, pool failure, alignment, 256 allocations and cleanup");
}
"""
if __name__ == "__main__":
    for mode in (0, 1):
        run(f"#define CONFIG_QCOM_TZMEM_MODE_SHMBRIDGE {mode}\n"+pre+query+code+tests)
