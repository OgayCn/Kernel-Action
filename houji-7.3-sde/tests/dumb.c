// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint64_t u64;
typedef unsigned long pgoff_t;
typedef int vm_fault_t;
#define PAGE_SHIFT 12
#define PAGE_SIZE (1U << PAGE_SHIFT)
#define ALIGN(x, n) (((x) + (n) - 1) & ~((n) - 1))
#define PAGE_ALIGN(x) ALIGN(x, PAGE_SIZE)
#define KERNEL_VERSION(a,b,c) (((a) << 16) | ((b) << 8) | (c))
#define LINUX_VERSION_CODE KERNEL_VERSION(7,3,6)
#define BIT_ULL(n) (UINT64_C(1) << (n))
#define MSM_BO_SCANOUT 1
#define MSM_BO_CACHED 0x10000
#define MSM_BO_WC 0x20000
#define MSM_BO_UNCACHED 0x40000
#define MSM_BO_EXTBUF 0x40000000
#define MSM_MADV_WILLNEED 0
#define ERR_PTR(e) ((void *)(intptr_t)(e))
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define ERR_CAST(p) ((void *)(p))
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define PTR_ERR_OR_ZERO(p) (IS_ERR(p) ? PTR_ERR(p) : 0)
#define DRM_ERROR(...)
#define DISP_DEV_ERR(...)
#define VERB(...)
#define WARN_ON(x) (x)
#define mutex_lock(l) do { assert(!*(l)); *(l) = true; } while (0)
#define msm_gem_get_aspace_device(a) (a)
#define to_msm_bo(o) ((struct msm_gem_object *)(o))
#define DMA_BIDIRECTIONAL 0
#define sg_dma_address(s) ((s)->addr)
#define sg_dma_len(s) ((s)->len)
#define for_each_sg(list, s, n, i) for ((i) = 0, (s) = (list); (i) < (n); ++(i), ++(s))
#define vm_flags_mod(v, add, del) ((v)->vm_flags = ((v)->vm_flags & ~(del)) | (add))
#define vm_get_page_prot(f) (f)
#define pgprot_writecombine(p) ((p) | WC_PROT)
#define pgprot_noncached(p) ((p) | NC_PROT)
#define fput(f) abort()
#define get_file(f) abort()
#define page_to_pfn(p) ((unsigned long)((p) - memory))
#define vmf_error(e) (e)
#define mutex_lock_interruptible(l) (assert(!*(l)), *(l) = true, 0)
#define mutex_unlock(l) (assert(*(l)), *(l) = false)

enum { VM_PFNMAP = 1, VM_MIXEDMAP = 2, WC_PROT = 4, NC_PROT = 8 };
enum { VM_FAULT_NOPAGE = 1, VM_FAULT_SIGBUS };
enum { OK, PIN_FAIL, SG_FAIL, NO_DEV, MAP_FAIL, SHORT_MAP } failure;
enum { PAGES = 3171, SIZE = 12988416, PAYLOAD = 4864 * 2670 };
struct device { int dummy; } cb;
struct drm_device { int dummy; } drm;
struct drm_file { int dummy; } file;
struct drm_mode_create_dumb { unsigned width, height, bpp, pitch, handle; u64 size; };
struct page { unsigned char bytes[PAGE_SIZE]; } memory[2 * PAGES];
struct scatterlist { u64 addr; unsigned len; bool mapped; };
struct sg_table { struct scatterlist sgl[3]; unsigned nents, orig_nents; };
struct drm_gem_object { struct drm_device *dev; size_t size; void *import_attach, *filp; };
struct msm_gem_object {
    struct drm_gem_object base;
    struct device *aspace, *local_dma_dev;
    struct page **pages;
    struct sg_table *sgt;
    unsigned flags, madv;
    bool vram_node, lock;
    struct page *backing[PAGES];
    bool pinned;
} bo[2];
struct vm_area_struct {
    unsigned vm_flags, vm_page_prot;
    unsigned long vm_pgoff, vm_start;
    void *vm_private_data, *vm_file;
} vma[2];
struct vm_fault { struct vm_area_struct *vma; unsigned long address; };
static unsigned handles, tables, maps, unmaps, inserted;

static int msm_gem_new_handle(struct drm_device *dev, struct drm_file *f, u64 size,
                              unsigned flags, unsigned *handle, const char *name)
{
    assert(dev == &drm && f == &file && handles < 2 && size == SIZE);
    struct msm_gem_object *b = &bo[handles];
    b->base = (struct drm_gem_object){ .dev = dev, .size = size };
    b->aspace = &cb;
    b->flags = flags;
    *handle = ++handles;
    return 0;
}

static struct page **drm_gem_get_pages(struct drm_gem_object *o)
{
    struct msm_gem_object *b = to_msm_bo(o);
    assert(!b->pinned && b->lock);
    if (failure == PIN_FAIL)
        return ERR_PTR(-ENOMEM);
    b->pinned = true;
    for (int i = 0; i < PAGES; ++i)
        b->backing[i] = memory + (b - bo) * PAGES + i;
    return b->backing;
}

static void drm_gem_put_pages(struct drm_gem_object *o, struct page **p, bool dirty, bool accessed)
{
    struct msm_gem_object *b = to_msm_bo(o);
    assert(b->pinned && b->backing == p && dirty == (failure == OK) && !accessed);
    b->pinned = false;
}

static struct sg_table *drm_prime_pages_to_sg(struct drm_device *d, struct page **p, int n)
{
    assert(d == &drm && n == PAGES);
    if (failure == SG_FAIL)
        return ERR_PTR(-ENOMEM);
    struct sg_table *t = calloc(1, sizeof(*t));
    assert(t);
    ++tables;
    t->nents = t->orig_nents = 3;
    t->sgl->addr = 0x1000000 + page_to_pfn(p[0]) * PAGE_SIZE;
    return t;
}

static int dma_map_sg(struct device *d, struct scatterlist *s, int n, int dir)
{
    assert(d == &cb && n == 3 && dir == DMA_BIDIRECTIONAL && !s->mapped);
    if (failure == MAP_FAIL)
        return 0;
    ++maps;
    s->mapped = true;
    s->len = SIZE - (failure == SHORT_MAP ? PAGE_SIZE : 0);
    return 1; /* DMA API merged the three entries. Unmap must still receive three. */
}

static void dma_unmap_sg(struct device *d, struct scatterlist *s, int n, int dir)
{
    assert(d == &cb && n == 3 && dir == DMA_BIDIRECTIONAL && s->mapped);
    ++unmaps;
    s->mapped = false;
}

#define sg_free_table(t) do { assert(!(t)->sgl->mapped); (t)->orig_nents = 0; } while (0)
#define kfree(t) do { assert(tables && !(t)->orig_nents); --tables; free(t); } while (0)

static int vmf_insert_mixed(struct vm_area_struct *v, unsigned long address, unsigned long pfn)
{
    assert(v->vm_page_prot == (VM_MIXEDMAP | WC_PROT));
    assert(pfn == (v - vma) * PAGES + ((address - v->vm_start) >> PAGE_SHIFT));
    ++inserted;
    return VM_FAULT_NOPAGE;
}

static struct page **get_pages_vram(struct drm_gem_object *o, int n)
{
    struct msm_gem_object *b = to_msm_bo(o);
    assert(b->vram_node && !b->pinned && b->lock && n == PAGES);
    b->pinned = true;
    b->backing[0] = memory;
    return b->backing;
}

static void put_pages_vram(struct drm_gem_object *o)
{
    struct msm_gem_object *b = to_msm_bo(o);
    assert(b->vram_node && b->pinned && b->pages == b->backing);
    b->pinned = false;
}

#include "dumb.inc"

static void test_prime_pin(void)
{
    struct msm_gem_object *b = &bo[0];
    b->base = (struct drm_gem_object){ .dev = &drm, .size = SIZE };
    b->flags = MSM_BO_WC;
    b->base.import_attach = b;
    assert(!msm_gem_prime_pin(&b->base) && !b->pinned);
    b->base.import_attach = NULL;
    for (failure = PIN_FAIL; failure <= SHORT_MAP; ++failure) {
        b->aspace = failure == NO_DEV ? NULL : &cb;
        assert(msm_gem_prime_pin(&b->base) == (failure <= SG_FAIL ? -ENOMEM : -EIO));
        assert(!b->lock && !b->pinned && !b->pages && !b->sgt && !b->local_dma_dev);
        assert(!tables && maps == unmaps);
    }
    assert(PTR_ERR(msm_gem_prime_get_sg_table(&b->base)) == -EINVAL);
    failure = SG_FAIL;
    b->vram_node = true;
    assert(msm_gem_prime_pin(&b->base) == -ENOMEM);
    assert(!b->pinned && !b->pages && !b->sgt && !tables);
    failure = OK;
    assert(!msm_gem_prime_pin(&b->base));
    assert(b->pinned && b->pages && b->sgt && tables == 1);
    struct sg_table *exported = msm_gem_prime_get_sg_table(&b->base);
    assert(!IS_ERR(exported) && exported != b->sgt && tables == 2);
    sg_free_table(exported);
    kfree(exported);
    put_pages(&b->base);
    assert(!b->sgt && !b->pinned && !b->pages && !tables && maps == unmaps);
    memset(b, 0, sizeof(*b));
    maps = unmaps = 0;
    puts("PASS PRIME imported pin, five native errors, VRAM cleanup, retry and SG export");
}

int main(void)
{
    test_prime_pin();
    for (unsigned i = 0; i < 2; ++i) {
        struct drm_mode_create_dumb a = { .width = 1200, .height = 2670, .bpp = 32 };
        struct msm_gem_object *b = &bo[i];
        assert(!msm_gem_dumb_create(&file, &drm, &a));
        assert(a.pitch == 4864 && a.size == SIZE && a.handle == i + 1);
        assert(b->flags == (MSM_BO_SCANOUT | MSM_BO_WC));
        vma[i] = (struct vm_area_struct){ .vm_private_data = &b->base, .vm_file = &file,
            .vm_flags = VM_PFNMAP, .vm_start = 0x4000000 + i * SIZE, .vm_pgoff = 123 };
        assert(!msm_gem_mmap_obj(&b->base, &vma[i]));
        assert(vma[i].vm_flags == VM_MIXEDMAP && vma[i].vm_file == &file && vma[i].vm_pgoff == 123);
        struct vm_fault fault = { &vma[i], vma[i].vm_start };
        /* Retry the second BO while the first mapping remains live. */
        if (i) {
            for (failure = PIN_FAIL; failure <= SHORT_MAP; ++failure) {
                b->aspace = failure == NO_DEV ? NULL : &cb;
                assert(msm_gem_fault(&fault) == (failure <= SG_FAIL ? -ENOMEM : -EIO));
                assert(!b->lock && !b->pinned && !b->pages && !b->sgt && !b->local_dma_dev);
                assert(!(b->flags & MSM_BO_EXTBUF) && tables == 1 && maps == unmaps + 1);
                assert(bo[0].sgt->sgl->mapped && inserted == PAGES);
            }
            failure = OK;
        }
        for (unsigned j = 0; j < PAGES; ++j, fault.address += PAGE_SIZE) {
            assert(msm_gem_fault(&fault) == VM_FAULT_NOPAGE && !b->lock);
            memset(b->pages[j]->bytes, 0x55 + i, j == PAGES - 1 ? PAYLOAD % PAGE_SIZE : PAGE_SIZE);
        }
        assert(b->local_dma_dev == &cb && b->sgt->nents == 1 && (b->flags & MSM_BO_EXTBUF));
        assert(b->pages[PAGES - 1]->bytes[PAYLOAD % PAGE_SIZE] == 0);
    }
    assert(inserted == 2 * PAGES && tables == 2 && maps == 3 && unmaps == 1);
    for (int i = 1; i >= 0; --i) {
        struct msm_gem_object *b = &bo[i];
        assert(b->pages[0]->bytes[0] == 0x55 + i && b->sgt->sgl->mapped);
        b->aspace = NULL; /* put_pages must use the original DMA device. */
        put_pages(&b->base);
        assert(!b->pages && !b->pinned && !b->local_dma_dev && !(b->flags & MSM_BO_EXTBUF));
        assert(tables == i && maps == unmaps + i);
    }
    puts("WC dumb: 2 x 4864 x 2670, 6342 CPU faults, DMA reuse and 5 failure retries passed");
    return 0;
}
