#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Only synthetic descriptors, lists and response codes. No kernel execution."""
from pathlib import Path
import runpy

here = Path(__file__).resolve().parent
h = runpy.run_path(str(here/"test-service-result.py"))
mapping = runpy.run_path(str(here/"test-service-mapping.py"))
pre = r"""
#include <stdlib.h>
#include <limits.h>
struct list_head { struct list_head *next, *prev; };
#define LIST_HEAD(n) struct list_head n = {&n, &n}
static void list_add_tail(struct list_head *l, struct list_head *h)
{
    l->next = h; l->prev = h->prev; h->prev->next = l; h->prev = l;
}
static void list_del(struct list_head *l) { l->prev->next = l->next; l->next->prev = l->prev; }
static void list_move_tail(struct list_head *l, struct list_head *h) { list_del(l); list_add_tail(l, h); }
#define list_for_each_entry(p,h,node) for ((p)=(void *)(h)->next; (void *)(p)!=(void *)(h); (p)=(void *)(p)->node.next)
#define list_for_each_entry_safe(p,q,h,node) for ((p)=(void *)(h)->next; (void *)(p)!=(void *)(h) && ((q)=(void *)(p)->node.next,1); (p)=(q))
#define SHMB_WORKER_THREAD 0
struct smcinvoke_worker_thread { int unused; };
static struct smcinvoke_worker_thread smcinvoke[1];
static int refs, modules, deletes, outcome, allocations, waits, wakes, bridge_postprocess_lock, g_smcinvoke_lock;
static int stopping;
static void __wakeup_postprocess_kthread(struct smcinvoke_worker_thread *worker)
{
    assert(worker == smcinvoke); wakes++;
}
static void *test_alloc(size_t size)
{
    if (fault == 18) return NULL;
    allocations++;
    return calloc(1,size);
}
#undef mutex_lock
#undef find_mem_obj_locked
#undef free_mem_obj_locked
static int freed;
#define find_mem_obj_locked(id,t) (fault == 20 ? NULL : mem_obj)
#define free_mem_obj_locked(p) do { assert(!(p)->binding && !(p)->p_addr); freed++; } while (0)
#undef mutex_unlock
#undef kfree
#undef dma_buf_unmap_attachment_unlocked
#undef dma_buf_detach
#define mutex_lock(p) assert(!(*(p))++)
#define mutex_unlock(p) assert((*(p))-- == 1)
#define kzalloc(n,f) test_alloc(n)
#define kfree(p) do { if ((void *)(p)==ids || (void *)(p)==perms) { assert(copies-- > 0); } else { free(p); assert(allocations-- > 0); } } while (0)
#define try_module_get(m) (fault == 19 ? 0 : ++modules)
#define module_put(m) assert(modules-- > 0)
#define get_dma_buf(p) (++refs)
#define dma_buf_unmap_attachment_unlocked(a,t,d) assert(maps-- > 0)
#define dma_buf_detach(d,a) assert(attached-- > 0)
#define dma_buf_put(d) assert(refs-- > 0)
#define pr_err_ratelimited(...)
#define msleep(n) do { assert(n == 30); ++waits; } while (0)
#define kthread_should_stop() stopping
static int qcom_tzmem_shm_bridge_create(u64 base, size_t bytes, u64 *handle)
{
    assert(bridge_postprocess_lock && !g_smcinvoke_lock && base == dma && bytes == mapped);
    assert(obj.map_pending && !obj.p_addr && !obj.p_addr_len);
    g_smcinvoke_lock = 1;
    assert(smcinvoke_map_mem_region_locked(&obj) == OBJECT_ERROR_BUSY);
    g_smcinvoke_lock = 0;
    ++registered;
    if (fault == 21) obj.mem_regn_ref_cnt.count = 0;
    if (fault == 10) return -EIO;
    *handle = 17;
    return 0;
}
static int qcom_scm_shm_bridge_delete(u64 handle)
{
    assert(bridge_postprocess_lock && !g_smcinvoke_lock && handle == 17);
    assert(refs && modules && maps && attached);
    ++deletes;
    return outcome;
}
"""
cases = r"""
static void release(struct smcinvoke_mem_obj *o)
{
    assert(g_smcinvoke_lock && o->binding);
    kref_put(&o->mem_map_obj_ref_cnt, del_mem_map_obj_locked);
    assert(!o->p_addr && !o->binding && !o->sgt && !o->buf_attach);
}

static void drain(int code)
{
    outcome = code;
    g_smcinvoke_lock = 0;
    smcinvoke_shmbridge_post_process();
    g_smcinvoke_lock = 1;
}

int main(void)
{
    int count = 0;
    for (int n = 1; n <= 128; ++n)
    for (fault = 0; fault <= 21; ++fault) {
        memset(&obj, 0, sizeof(obj));
        obj.mem_regn_ref_cnt.count = 1;
        obj.dma_buf = &buffer;
        mapped = buffer.size = 4096*n;
        dma = 8192;
        list.orig_nents = n;
        list.nents = 1;
        for (int i = 0; i < n; ++i)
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
        g_smcinvoke_lock = 1; registered = deletes = waits = wakes = 0;
        freed = 0;
        int rc = smcinvoke_map_mem_region_locked(&obj);
        assert(g_smcinvoke_lock && !copies && !obj.map_pending && !bridge_postprocess_lock);
        assert(registered == (!fault || fault == 10 || fault >= 20));
        assert(freed == (fault == 21));
        if (fault >= 20) {
            assert(rc == OBJECT_ERROR_BADOBJ && wakes == 1 && refs == 1 && maps == 1);
            drain(0);
            assert(deletes == 1);
        }
        if (fault) assert(rc && !obj.p_addr && !obj.p_addr_len && !obj.binding);
        else {
            struct smcinvoke_mem_obj twin = {.dma_buf = &buffer, .mem_regn_ref_cnt = {1}};
            struct dma_buf other = {.size = mapped};
            struct smcinvoke_mem_obj alias = {.dma_buf = &other, .mem_regn_ref_cnt = {1}};
            assert(!rc && obj.p_addr == dma && obj.p_addr_len == mapped && obj.binding);
            assert(smcinvoke_map_mem_region_locked(&alias) && !alias.binding);
            assert(!smcinvoke_map_mem_region_locked(&twin) && twin.binding == obj.binding);
            assert(registered == 1 && obj.binding->users == 2 && refs == 1 && modules == 1);
            release(n%2 ? &twin : &obj);
            drain(0);
            assert(!deletes && !wakes);
            release(n%2 ? &obj : &twin);
            assert(wakes == 1 && refs && attached == 1 && maps == 1);
            for (int i = 0; i < n%4; ++i) {
                drain(-EBUSY);
                assert(smcinvoke_map_mem_region_locked(&alias) != 0);
                assert(refs && attached == 1 && maps == 1 && waits == i+1 && modules == 1);
            }
            drain(0);
            assert(deletes == 1+n%4);
        }
        assert(!obj.mem_map_obj_ref_cnt.count && !obj.sgt && !obj.buf_attach && !maps && !attached);
        assert(!refs && !modules && !allocations && !copies && n3_bindings.next == &n3_bindings);
        ++count;
    }
    for (int i = 0; i < 2; ++i) {
        obj.mem_regn_ref_cnt.count = 1;
        fault = 0;
        waits = deletes = 0;
        assert(!smcinvoke_map_mem_region_locked(&obj));
        struct n3_binding *link = obj.binding;
        release(&obj);
        for (int j = 0; j < 6; ++j) drain(i ? -EIO : -EBUSY);
        assert(link->quarantined && !link->users && modules && refs && attached && maps);
        assert(deletes == (i ? 1 : 4) && waits == (i ? 0 : 3));
        /* Discard the synthetic fixture only. No such override exists in the driver. */
        list_del(&link->list);
        free(link);
        allocations = modules = refs = attached = maps = 0;
    }
    printf("PASS %d synthetic bindings, duplicate users, retry and two retained failures\n", count);
}
"""


def test(file, owner=None):
    src = file.read_text()
    stub = mapping["pre"].split("static int qtee_shmbridge_register(")[0]
    stub = stub.replace("u64 p_addr, p_addr_len, shmbridge_handle;", "u64 p_addr, p_addr_len; struct n3_binding *binding;")
    stub = stub.replace("registered, locked;", "registered, g_smcinvoke_lock;").replace("assert(locked &&", "assert(g_smcinvoke_lock &&")
    body = (file.parent/"service-binding.h").read_text()
    body += h["extract"](src[src.rindex("\nstatic void del_mem_map_obj_locked("):], "static void del_mem_map_obj_locked(")
    for sig in ("static int smci_check_range(", "static int smcinvoke_create_bridge(",
                "static int32_t smcinvoke_map_mem_region_locked("):
        body += h["extract"](src, sig)
    setup, main = pre, cases
    if owner:
        stub, setup, main = runpy.run_path(str(here/"test-service-guard.py"))["augment"](stub, pre, cases, owner)
    h["run"](stub+setup+body+main)
