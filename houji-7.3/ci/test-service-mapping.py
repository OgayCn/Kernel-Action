#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the N3 mapping decisions with synthetic scatter lists and refcounts."""
from pathlib import Path
import runpy

h = runpy.run_path(str(Path(__file__).with_name("test-service-result.py")))
pre = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint64_t u64;
#define PAGE_ALIGNED(x) (!((x) & 4095))
#define U64_MAX UINT64_MAX
#define KERNEL_VERSION(a,b,c) ((a)*10000+(b)*100+(c))
#define LINUX_VERSION_CODE KERNEL_VERSION(7,3,6)
#define PERM_READ 4
#define PERM_WRITE 2
#define QCOM_SCM_PERM_RW 6
#define QCOM_SCM_VMID_HLOS 3
#define OBJECT_ERROR_BUSY -5
#define OBJECT_ERROR_KMEM -4
#define OBJECT_ERROR_INVALID -3
#define OBJECT_ERROR_BADOBJ -2
#define OBJECT_OK 0
#define pr_err(...)
#define IS_ERR(p) (!(p))
#define trace_smcinvoke_create_bridge(a,b)
struct scatterlist { u64 phys; size_t length; int page; };
struct sg_table { struct scatterlist *sgl; unsigned nents, orig_nents; };
struct dma_buf { size_t size; };
struct dma_buf_attachment { int unused; };
struct kref { int count; };
struct smcinvoke_mem_obj {
    int mem_region_id, mem_map_obj_id;
    struct dma_buf *dma_buf;
    struct dma_buf_attachment *buf_attach;
    struct sg_table *sgt;
    struct kref mem_regn_ref_cnt, mem_map_obj_ref_cnt;
    bool map_pending;
    u64 p_addr, p_addr_len, shmbridge_handle;
};
static struct smcinvoke_mem_obj obj;
static struct dma_buf_attachment attachment;
static struct scatterlist pieces[128];
static struct sg_table list = {pieces, 1, 1};
static struct dma_buf buffer;
static u64 dma;
static size_t mapped;
static int fault, attached, maps, copies, registered, locked;
static uint32_t ids[2], perms[2];
#define container_of(p,type,field) ((type *)((char *)(p) - offsetof(type,field)))
#define sg_dma_address(p) dma
#define sg_dma_len(p) mapped
#define sg_page(p) ((p)->page)
#define sg_phys(p) ((p)->phys)
#define for_each_sgtable_sg(t,p,i) for ((p)=(t)->sgl,(i)=0;(i)<(t)->orig_nents;++(i),++(p))
#define kref_init(p) ((p)->count=1)
#define kref_read(p) ((p)->count)
#define kref_get(p) (++(p)->count)
static void kref_put(struct kref *p, void (*fn)(struct kref *))
{
    assert(locked && p->count > 0);
    if (!--p->count) fn(p);
}
#define free_mem_obj_locked(p) assert(0)
#define dma_buf_attach(p,d) (fault == 1 ? NULL : (++attached, &attachment))
#define dma_buf_map_attachment_unlocked(a,d) (fault == 2 ? NULL : (++maps, &list))
#define dma_buf_unmap_attachment_unlocked(a,t,d) assert(maps-- == 1)
#define dma_buf_detach(d,a) assert(attached-- == 1)
#define mutex_lock(p) assert(!locked++)
#define mutex_unlock(p) assert(locked-- == 1)
#define find_mem_obj_locked(id,t) 1
#define next_mem_map_obj_id_locked() 13
#define qcom_tzmem_bridge_active() (fault != 3)
#define mem_buf_dma_buf_exclusive_owner(p) ((void)(p), fault != 4)
static int mem_buf_dma_buf_copy_vmperm(struct dma_buf *b, int **v, int **p, int *n)
{
    if (fault == 5) return -EINVAL;
    *v = (int *)ids; *p = (int *)perms;
    *n = fault == 6 ? 0 : fault == 7 ? 2 : 1;
    ids[0] = fault == 8 ? 7 : 3;
    perms[0] = fault == 9 ? 4 : 6;
    copies += 2;
    return 0;
}
#define kfree(p) assert(copies-- > 0)
static int32_t smcinvoke_map_mem_region_locked(struct smcinvoke_mem_obj *);
static int qtee_shmbridge_register(u64 addr, size_t size, uint32_t *v, uint32_t *p,
                                   uint32_t n, int perm, uint64_t *handle)
{
    assert(addr == dma && size == mapped && n == 1 && *v == 3 && *p == 6 && perm == 6);
    assert(!locked && !obj.p_addr && !obj.p_addr_len && obj.map_pending);
    locked = 1;
    assert(smcinvoke_map_mem_region_locked(&obj) == OBJECT_ERROR_BUSY);
    locked = 0;
    ++registered;
    if (fault == 10) return -EIO;
    *handle = 17;
    return 0;
}
"""
tests = r"""
int main(void)
{
    unsigned count = 0;
    for (unsigned n = 1; n <= 128; ++n)
    for (fault = 0; fault < 18; ++fault) {
        memset(&obj, 0, sizeof(obj));
        obj.mem_regn_ref_cnt.count = 1;
        obj.dma_buf = &buffer;
        mapped = buffer.size = 4096*n;
        dma = 8192;
        list.orig_nents = n;
        list.nents = 1;
        for (int i = 0; i < (int)n; ++i)
            pieces[i] = (struct scatterlist){dma+4096*i,4096,1};
        switch (fault) {
        case 11: pieces[n-1].phys += 4096; break;
        case 12: list.nents = 2; break;
        case 13: pieces[n-1].length = 4095; break;
        case 14: pieces[0].page = 0; break;
        case 15: mapped -= 1; break;
        case 16: dma = UINT64_MAX - 4095; break;
        case 17: dma++; break;
        }
        locked = 1; registered = 0;
        int rc = smcinvoke_map_mem_region_locked(&obj);
        assert(locked && !copies && !obj.map_pending);
        assert(registered == (!fault || fault == 10));
        if (fault) assert(rc && !obj.p_addr && !obj.p_addr_len && !obj.shmbridge_handle);
        else {
            assert(!rc && obj.p_addr == dma && obj.p_addr_len == mapped && obj.shmbridge_handle == 17);
            assert(obj.mem_map_obj_ref_cnt.count == 1 && maps == 1 && attached == 1);
            kref_put(&obj.mem_map_obj_ref_cnt, del_mem_map_obj_locked);
        }
        assert(!obj.mem_map_obj_ref_cnt.count && !obj.sgt && !obj.buf_attach && !maps && !attached);
        ++count;
    }
    printf("PASS %u N3 scatter list, ownership, attachment, pending and release cases\n", count);
}
"""


def test(path):
    data = path.read_text()
    body = "".join(h["extract"](data, sig) for sig in ("static int smci_check_range(",
        "static int smcinvoke_create_bridge(", "static int32_t smcinvoke_map_mem_region_locked("))
    pos = data.rindex("\nstatic void del_mem_map_obj_locked(")
    h["run"](pre+h["extract"](data[pos:], "static void del_mem_map_obj_locked(")+body+tests)
