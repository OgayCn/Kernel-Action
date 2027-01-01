// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#define KERNEL_VERSION(x, y, z) (((x) << 16) + ((y) << 8) + (z))
#define LINUX_VERSION_CODE KERNEL_VERSION(7, 3, 6)
#define BUG_ON(x) assert(!(x))
#define WARN_ON(x) ({ bool bad = !!(x); assert(!bad); bad; })
#define IS_ERR_OR_NULL(p) (!(p) || (uintptr_t)(p) >= (uintptr_t)-4095)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define dma_resv_assert_held(r) assert((r)->locked)
#define dma_resv_lock(r, ctx) do { assert(!(r)->locked); (r)->locked = true; } while (0)
#define dma_resv_unlock(r) do { assert((r)->locked); (r)->locked = false; } while (0)
struct dma_resv { bool locked; };
struct iosys_map { void *vaddr; bool is_iomem; };
#define iosys_map_clear(p) (*(p) = (struct iosys_map){0})
#define iosys_map_set_vaddr(p, v) (*(p) = (struct iosys_map){.vaddr = (v)})
#define iosys_map_is_null(p) (!(p)->vaddr)
#define iosys_map_is_set(p) (!!(p)->vaddr)
#define iosys_map_is_equal(p, q) ((p)->vaddr == (q)->vaddr && (p)->is_iomem == (q)->is_iomem)
struct dma_buf;
struct dma_buf_ops {
    int (*vmap)(struct dma_buf *, struct iosys_map *);
    void (*vunmap)(struct dma_buf *, struct iosys_map *);
};
struct dma_buf {
    struct dma_resv *resv;
    struct dma_buf_ops *ops;
    int vmapping_counter;
    struct iosys_map vmap_ptr;
};
struct dma_buf_attachment { struct dma_buf *dmabuf; };
struct drm_gem_object;
struct drm_gem_object_funcs {
    int (*vmap)(struct drm_gem_object *, struct iosys_map *);
    void (*vunmap)(struct drm_gem_object *, struct iosys_map *);
};
struct drm_gem_object {
    struct dma_resv *resv;
    struct dma_buf_attachment *import_attach;
    struct drm_gem_object_funcs *funcs;
};

static int local, exported, maps, unmaps;
static bool fail;
static int native_error;
static void *msm_gem_get_vaddr(struct drm_gem_object *obj)
{
    assert(!obj->import_attach && obj->resv->locked && !local);
    if (native_error)
        return native_error > 0 ? NULL : (void *)(intptr_t)native_error;
    ++local;
    return &local;
}
static void msm_gem_put_vaddr(struct drm_gem_object *obj)
{
    assert(!obj->import_attach && obj->resv->locked && local == 1);
    --local;
}
static int exporter_map(struct dma_buf *buf, struct iosys_map *map)
{
    assert(buf->resv->locked && !exported);
    if (fail)
        return -ENOMEM;
    ++maps;
    ++exported;
    *map = (struct iosys_map){&exported, true};
    return 0;
}
static void exporter_unmap(struct dma_buf *buf, struct iosys_map *map)
{
    assert(buf->resv->locked && exported == 1 && map->vaddr == &exported && map->is_iomem);
    ++unmaps;
    --exported;
}
#include "vmap.inc"

int main(void)
{
    struct dma_resv shared = {0}, own = {0};
    struct dma_buf_ops ops = {exporter_map, exporter_unmap};
    struct dma_buf buf = { .resv = &shared, .ops = &ops };
    struct dma_buf_attachment attachment = { &buf };
    struct drm_gem_object_funcs funcs = {msm_gem_prime_vmap, msm_gem_prime_vunmap};
    struct drm_gem_object imported = { &shared, &attachment, &funcs };
    struct drm_gem_object native = { &own, NULL, &funcs };
    struct iosys_map a = {0}, b = {0};

    for (int i = 0; i < 32; ++i) {
        fail = true;
        assert(drm_gem_vmap(&imported, &a) == -ENOMEM);
        assert(!shared.locked && !buf.vmapping_counter && !a.vaddr && !exported);
        fail = false;
        assert(!drm_gem_vmap(&imported, &a) && !drm_gem_vmap(&imported, &b));
        assert(maps == i + 1 && buf.vmapping_counter == 2 && iosys_map_is_equal(&a, &b));
        drm_gem_vunmap(&imported, &a);
        assert(!a.vaddr && !shared.locked && exported == 1 && buf.vmapping_counter == 1);
        drm_gem_vunmap(&imported, &b);
        assert(!b.vaddr && !shared.locked && !exported && !buf.vmapping_counter && maps == unmaps);
        const int errors[] = {-ENOMEM, -EBUSY, -EIO, -EOVERFLOW, 1};
        for (int k = 0; k < 5; ++k) {
            native_error = errors[k];
            int expected = native_error > 0 ? -ENOMEM : native_error;
            assert(drm_gem_vmap(&native, &a) == expected);
            assert(!own.locked && !local && !a.vaddr && !a.is_iomem);
        }
        native_error = 0;
        assert(!drm_gem_vmap(&native, &a) && a.vaddr == &local && !a.is_iomem);
        drm_gem_vunmap(&native, &a);
        assert(!own.locked && !a.vaddr && !local);
    }
    puts("PASS 32 PRIME vmap error, double map, final unmap and native GEM cycles");
    return 0;
}
