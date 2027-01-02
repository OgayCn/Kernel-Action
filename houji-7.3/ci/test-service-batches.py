#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the staged table walk on ordinary integers. No physical pages, firmware or I/O."""
from pathlib import Path
import runpy

h = runpy.run_path(str(Path(__file__).with_name("test-service-result.py")))
model = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
typedef uint32_t u32;
typedef uint64_t u64, dma_addr_t, ktime_t;
#define PAGE_SIZE 4096
#define PAGE_ALIGNED(x) (!((x) % PAGE_SIZE))
#define BATCH_MAX_SIZE (2*1024*1024)
#define BATCH_MAX_SECTIONS 32
#define VMID_HLOS 3
#define HLOS_DEST_ARR_SIZE 1
#define PERM_READ 4
#define PERM_WRITE 2
#define PERM_EXEC 1
#define le32_to_cpu(x) (x)
struct scatterlist { unsigned page, length, offset; struct scatterlist *next; };
struct sg_table { struct scatterlist *sgl; unsigned nents, orig_nents; };
struct qcom_scm_mem_map_info { u64 key, size; };
struct qcom_scm_current_perm_info { unsigned vmid; unsigned unused[5]; };
struct hyp_assign_debug_track { int dummy; };
#define sg_page(p) ((p)->page)
#define sg_next(p) ((p)->next)
#define page_to_phys(p) (p)
#define page_to_pfn(p) (p)
#define pfn_to_page(p) (p)
#define for_each_sg(first,p,n,i) for ((p)=(first),(i)=0; (unsigned)(i)<(n); (i)++,(p)=sg_next(p))
#define kcalloc(n,size,g) calloc(n,size)
#define kmalloc_array(n,size,g) calloc(n,size)
#define kfree(p) free(p)
#define ktime_get() 1
#define ktime_us_delta(x,y) ((x)-(y))
#define div64_u64(x,y) (assert(y), (x)/(y))
#define pr_err(...)
#define trace_hyp_assign_end(t,avg) do { (void)(t); (void)(avg); } while (0)
#define trace_hyp_assign_batch_start(t,n)
#define trace_hyp_assign_batch_end(ret,t) ((void)(t))
#define check_debug_tracking(...)
#define update_debug_tracking(...)
static int maps, calls, fail, reclaim_error, alloc_fail, reclaimed, expected_ids;
static unsigned total, completed, marked, goal;
#define dma_map_single(dev,b,len,dir) (++maps)
static int map_failed(dma_addr_t x)
{
    assert(x == 1 && maps == 1);
    if (alloc_fail == calls+1) {
        maps--;
        return 1;
    }
    return 0;
}
#define dma_mapping_error(dev,x) map_failed(x)
#define dma_unmap_single(dev,x,len,dir) assert((x)==1 && maps-- == 1)
static void set_page_private(unsigned page, u64 value)
{
    assert(page && value == 1);
    marked++;
}
static void qcom_scm_populate_mem_map_info(struct qcom_scm_mem_map_info *r, u64 key, u64 size)
{
    r->key = key;
    r->size = size;
}
static int qcom_scm_assign_mem_regions(struct qcom_scm_mem_map_info *r, size_t bytes,
        u32 *source, size_t src_bytes, struct qcom_scm_current_perm_info *d, size_t dest_bytes)
{
    unsigned n = bytes/sizeof(*r);
    assert(n && n <= 32 && completed+n <= goal && maps == 1);
    assert(dest_bytes == expected_ids*sizeof(*d) && src_bytes == sizeof(*source));
    for (unsigned i=0; i<n; ++i)
        assert(r[i].key == (completed+i+1)*1024 && r[i].size);
    if (++calls == fail) return -EIO;
    completed += n;
    return 0;
}
static int _hyp_assign_table(struct sg_table *t, unsigned count, u32 *src, int ids,
                             int *dest, int *perms, int size, bool rollback)
{
    assert(t->nents == total && count == completed && count && !rollback);
    assert(!maps && size == 1 && ids == expected_ids);
    for (int i=0; i<ids; ++i) assert(src[i] == (u32)i+20);
    reclaimed++;
    return reclaim_error;
}
"""
tests = r"""
int main(void)
{
    struct scatterlist sg[130];
    struct sg_table table = { .sgl = sg };
    struct qcom_scm_current_perm_info dest[8] = {0};
    unsigned source = VMID_HLOS;
    unsigned checked = 0, failures = 0, mapping = 0;
    for (int i=0; i<8; ++i) dest[i].vmid = i+20;
    assert(rollback_batched_assign(&table,1,dest,0)==-EINVAL);
    assert(rollback_batched_assign(&table,1,dest,23)==-EINVAL);
    for (goal=1; goal<=128; ++goal)
    for (unsigned pattern=0; pattern<3; ++pattern) {
        total = table.nents = table.orig_nents = goal+2;
        unsigned pages = 0;
        for (unsigned i=0; i<total; ++i) {
            unsigned len = pattern == 0 ? 1 : pattern == 1 ? 257 : (19*i)%171+1;
            sg[i]=(struct scatterlist){(i+1)*1024, len*PAGE_SIZE, 0, i+1<total ? &sg[i+1] : NULL};
            if (i<goal) pages+=len;
        }
        assert(!check_assignment_span(&table,goal));
        assert(check_assignment_span(&table,0) && check_assignment_span(&table,total+1));
        sg[goal-1].offset=1;
        assert(check_assignment_span(&table,goal));
        sg[goal-1].offset=0;
        sg[goal].length=0;
        assert(check_assignment_span(&table,total) && !check_assignment_span(&table,goal));
        marked=0;
        set_each_page_of_sg(&table,goal,1);
        assert(marked == pages);
        int batches = 0;
        for (fail=0; fail<=batches; ++fail) {
            for (int mode=0; mode<4; ++mode) {
                completed = calls = reclaimed = 0;
                expected_ids = (goal+mode)%8+1;
                source = mode == 2 ? 5 : VMID_HLOS;
                reclaim_error = mode == 1 ? -EIO : 0;
                int rc = batched_hyp_assign(&table, goal, &source, sizeof(source), dest,
                                             sizeof(*dest)*expected_ids, NULL, mode!=3);
                assert(!maps);
                if (!fail) {
                    assert(!rc && completed==goal && !reclaimed);
                    batches=calls;
                } else {
                    assert(calls==fail && completed<goal);
                    assert(reclaimed==(fail>1 && mode<2));
                    assert(rc==(fail>1 && (mode==1 || mode==2) ? -EADDRNOTAVAIL : -EIO));
                    ++failures;
                }
                ++checked;
            }
        }
        fail=0;
        source=VMID_HLOS;
        expected_ids=1;
        for (alloc_fail=1; alloc_fail<=batches; ++alloc_fail) {
            calls=reclaimed=completed=0;
            assert(batched_hyp_assign(&table,goal,&source,sizeof(source),dest,sizeof(*dest),NULL,true)==-EADDRNOTAVAIL);
            assert(calls == alloc_fail-1 && !reclaimed && !maps && completed<goal);
            ++mapping;
        }
        alloc_fail=0;
    }
    printf("PASS %u batch walks, %u injected failures, %u DMA failures, 384 prefixes\n",checked,failures,mapping);
}
"""


def test(folder):
    src = (folder/"secure_buffer.c").read_text()
    body = "".join(h["extract"](src, sig) for sig in
                   ("static int check_assignment_span(", "static unsigned int get_batches_from_sgl(",
                    "static inline int rollback_batched_assign(", "static int batched_hyp_assign(",
                    "static inline void set_each_page_of_sg("))
    h["run"](model+body+tests)
