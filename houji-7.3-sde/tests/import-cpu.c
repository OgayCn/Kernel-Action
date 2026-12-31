// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef unsigned int pgprot_t;
#define U8_MAX UINT8_MAX
#define PAGE_KERNEL 0
#define PAGE_SHIFT 12
#define VM_MAP 1
#define pgprot_writecombine(p) ((p) + 1)
#define MSM_MADV_WILLNEED 1
#define DMA_BIDIRECTIONAL 0
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define ERR_PTR(e) ((void *)(intptr_t)(e))
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define WARN_ON(b) (!!(b))
#define DISP_DEV_ERR(...) ((void)0)
#define mutex_lock(p) do { assert(!*(p)); *(p) = true; } while (0)
#define mutex_unlock(p) do { assert(*(p)); *(p) = false; } while (0)
#define mutex_is_locked(p) (*(p))
#define dma_resv_lock(p, ctx) mutex_lock(p)
#define dma_resv_unlock(p) mutex_unlock(p)
#define IOSYS_MAP_INIT_VADDR(p) { .vaddr = (p) }
#define iosys_map_clear(m) (*(m) = (struct iosys_map){0})
#define iosys_map_is_null(m) (!(m)->vaddr)

struct iosys_map { void *vaddr; bool is_iomem; };
struct dma_buf { bool *resv; };
struct dma_buf_attachment { struct dma_buf *dmabuf; };
struct drm_gem_object { struct dma_buf_attachment *import_attach; unsigned size; };
struct msm_gem_object {
	struct drm_gem_object base;
	void *vaddr, *local_dma_dev;
	bool lock;
	unsigned madv;
	uint8_t vmap_count;
};
#define to_msm_bo(p) ((struct msm_gem_object *)(p))
struct page { int data; };
static struct page page, *p = &page;
static bool locked, active, mapped, native;
static int fault, begins, ends, maps, unmaps;
static struct page **get_pages(struct drm_gem_object *obj)
{
	return fault == 1 ? ERR_PTR(-ENOMEM) : &p;
}
static void *vmap(struct page **pages, unsigned n, int flags, pgprot_t prot)
{
	assert(pages == &p && n == 1 && prot == 1 && !native && !active);
	native = true;
	return *pages;
}
static void vunmap(void *v) { assert(native && v == p); native = false; }
static int dma_buf_begin_cpu_access(struct dma_buf *b, int direction)
{
	assert(!*b->resv && !active && !mapped);
	if (fault == 2)
		return -EIO;
	active = true;
	++begins;
	return 0;
}
static int dma_buf_end_cpu_access(struct dma_buf *b, int direction)
{
	assert(!*b->resv && active && !mapped);
	active = false;
	++ends;
	return 0;
}
static int dma_buf_vmap(struct dma_buf *b, struct iosys_map *m)
{
	assert(*b->resv && active && !mapped);
	if (fault == 3)
		return -ENOMEM;
	mapped = true;
	++maps;
	*m = (struct iosys_map){p, fault == 4};
	return 0;
}
static void dma_buf_vunmap(struct dma_buf *b, struct iosys_map *m)
{
	assert(*b->resv && active && mapped && m->vaddr == p && m->is_iomem == (fault == 4));
	mapped = false;
	++unmaps;
}
#include "import.inc"

int main(void)
{
	struct dma_buf buf = {&locked};
	struct dma_buf_attachment attach = {&buf};
	struct msm_gem_object bo = { .base = {&attach, 4096} };
	const int errors[] = {0, -ENOMEM, -EIO, -ENOMEM, -EOPNOTSUPP};

	for (int round = 0; round < 32; ++round) {
		for (fault = 1; fault <= 4; ++fault) {
			assert(msm_gem_get_vaddr(&bo.base) == ERR_PTR(errors[fault]));
			assert(!bo.lock && !bo.vaddr && !bo.vmap_count && !active && !locked);
			assert(!mapped && begins == ends && maps == unmaps);
		}
		fault = 0;
		int before = begins;
		for (int i = 0; i < U8_MAX; ++i)
			assert(msm_gem_get_vaddr(&bo.base) == p);
		assert(msm_gem_get_vaddr(&bo.base) == ERR_PTR(-EOVERFLOW));
		assert(begins == before + 1 && active && mapped && !locked && !bo.lock);
		for (int i = 0; i < U8_MAX; ++i) {
			assert(active && mapped && bo.vmap_count == U8_MAX - i);
			msm_gem_put_vaddr(&bo.base);
		}
		assert(!bo.lock && !bo.vaddr && !bo.vmap_count && !active && !locked);
		assert(!mapped && begins == ends && maps == unmaps);
	}
	bo.base.import_attach = NULL;
	bo.local_dma_dev = &buf;
	assert(msm_gem_get_vaddr(&bo.base) == p);
	msm_gem_put_vaddr(&bo.base);
	assert(native && bo.vaddr == p && !bo.vmap_count);
	mutex_lock(&bo.lock);
	msm_gem_vunmap_locked(&bo.base);
	mutex_unlock(&bo.lock);
	assert(!native && !bo.vaddr);
	puts("PASS 32 CPU access cycles, import errors, I/O mapping rejection, nested users and local cache");
	return 0;
}
