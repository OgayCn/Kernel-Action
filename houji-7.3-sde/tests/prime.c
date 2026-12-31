// SPDX-License-Identifier: GPL-2.0-only
/* Ordinary SDE import. Real PRIME caller, dma-buf wrappers and destroy path. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define PTR_ERR(p) ((intptr_t)(p))
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define ERR_CAST(p) ((void *)(p))
#define DRM_ERROR(...) ((void)0)
#define WARN_ON(x) ({ bool bad = !!(x); assert(!bad); bad; })
#define might_sleep() ((void)0)
#define mutex_lock(p) do { assert(!*(p)); *(p) = true; } while (0)
#define mutex_unlock(p) do { assert(*(p)); *(p) = false; } while (0)
#define dma_resv_lock(r, ctx) mutex_lock(&(r)->locked)
#define dma_resv_unlock(r) mutex_unlock(&(r)->locked)

enum dma_data_direction { DMA_BIDIRECTIONAL };
struct dma_resv { bool locked; };
struct dma_buf { int refs; struct dma_resv *resv; };
struct dma_buf_attachment { struct dma_buf *dmabuf; };
struct device { int unused; };
struct sg_table { int unused; };
struct drm_gem_object {
    struct dma_resv _resv, *resv;
    struct dma_buf_attachment *import_attach;
    struct dma_buf *dma_buf;
    int refs;
};
struct drm_device;
struct drm_driver {
    struct drm_gem_object *(*gem_prime_import)(struct drm_device *, struct dma_buf *);
    struct drm_gem_object *(*gem_prime_import_sg_table)(struct drm_device *,
            struct dma_buf_attachment *, struct sg_table *);
};
struct drm_device { struct drm_driver *driver; bool object_name_lock; };
struct drm_file { struct { bool lock; } prime; };

static enum { KMS, ATTACH, MAP, IMPORT, INSERT, OK } fault;
static struct dma_resv reservation;
static struct dma_buf buf = {1, &reservation}; /* exporting file */
static struct device target;
static struct dma_buf_attachment attachment = { &buf };
static struct sg_table table;
static struct drm_gem_object gem;
static struct drm_file file;
static struct drm_device drm;
static bool attached, mapped, cached;
static unsigned int maps, unmaps;

static void get_dma_buf(struct dma_buf *b)
{
    assert(b == &buf && b->refs > 0);
    ++b->refs;
}
static struct dma_buf *dma_buf_get(int fd)
{
    assert(fd == 7);
    get_dma_buf(&buf);
    return &buf;
}
static void dma_buf_put(struct dma_buf *b)
{
    assert(b == &buf && !reservation.locked && b->refs > 1);
    --b->refs;
}
static struct dma_buf_attachment *dma_buf_attach(struct dma_buf *b, struct device *d)
{
    assert(b == &buf && d == &target && !reservation.locked && !attached);
    if (fault == ATTACH)
        return ERR_PTR(-ENODEV);
    attached = true;
    return &attachment;
}
static void dma_buf_detach(struct dma_buf *b, struct dma_buf_attachment *a)
{
    assert(b == &buf && a == &attachment && attached && !mapped && !reservation.locked);
    attached = false;
}
static struct sg_table *dma_buf_map_attachment(struct dma_buf_attachment *a,
                                                enum dma_data_direction dir)
{
    assert(attached && !mapped && a == &attachment && dir == DMA_BIDIRECTIONAL);
    assert(reservation.locked);
    ++maps;
    if (fault == MAP)
        return ERR_PTR(-EIO);
    mapped = true;
    return &table;
}
static void dma_buf_unmap_attachment(struct dma_buf_attachment *a, struct sg_table *sg,
                                      enum dma_data_direction dir)
{
    assert(attached && mapped && a == &attachment && dir == DMA_BIDIRECTIONAL);
    assert(reservation.locked && sg == &table);
    ++unmaps;
    mapped = false;
}
#include "core.inc"

static struct drm_gem_object *import_sg(struct drm_device *dev,
                                      struct dma_buf_attachment *a, struct sg_table *sg)
{
    assert(dev == &drm && a == &attachment && sg == &table && mapped && !reservation.locked);
    if (fault == IMPORT)
        return ERR_PTR(-ENOMEM);
    /* drm_gem_private_object_init supplies a local reservation by default. */
    gem = (struct drm_gem_object){ .resv = &gem._resv, .refs = 1 };
    return &gem;
}
static struct drm_gem_object *ordinary_import(struct drm_device *dev, struct dma_buf *dma_buf)
{
    struct { bool get_address_space_device; } ops = { fault != KMS };
    struct { typeof(ops) *funcs; } display = { &ops }, *kms = &display;
    struct device *attach_dev = &target;
    struct dma_buf_attachment *attach;
    struct sg_table *sgt;
    struct drm_gem_object *obj;
    int ret;

    assert(file.prime.lock && dev->object_name_lock && !reservation.locked);
#include "import.inc"

static int lookup(struct dma_buf *b, uint32_t *handle)
{
    assert(b == &buf && file.prime.lock);
    if (!cached)
        return -ENOENT;
    *handle = 9;
    return 0;
}
#define drm_prime_lookup_buf_handle(p, b, h) lookup(b, h)
#define drm_gem_prime_import(dev, b) (assert(0), NULL)
static int drm_gem_handle_create_tail(struct drm_file *f, struct drm_gem_object *obj,
                                      uint32_t *handle)
{
    assert(f == &file && obj == &gem && gem.import_attach == &attachment);
    assert(gem.resv == buf.resv && gem.dma_buf == &buf && !reservation.locked);
    ++gem.refs;
    *handle = 9;
    mutex_unlock(&drm.object_name_lock);
    return 0;
}
static void drm_gem_object_put(struct drm_gem_object *obj)
{
    assert(obj == &gem && gem.refs > 0);
    if (!--gem.refs)
        drm_prime_gem_destroy(obj, &table);
}
static int insert(struct dma_buf *b, uint32_t handle)
{
    assert(file.prime.lock && !cached && b == &buf && handle == 9);
    if (fault == INSERT)
        return -ENOSPC;
    cached = true;
    return 0;
}
#define drm_prime_add_buf_handle(p, b, h) insert(b, h)
static void drm_gem_handle_delete(struct drm_file *f, uint32_t handle)
{
    assert(f == &file && handle == 9 && gem.refs == 1);
    cached = false;
    dma_buf_put(gem.dma_buf);
    drm_gem_object_put(&gem);
}
#include "caller.inc"

int main(void)
{
    struct drm_driver driver = {ordinary_import, import_sg};
    const int errors[] = { -EINVAL, -ENODEV, -EIO, -ENOMEM, -ENOSPC, 0 };
    drm.driver = &driver;
    for (int i = 0; i < 32; ++i) {
        for (fault = KMS; fault <= OK; ++fault) {
            uint32_t handle = 0;
            maps = unmaps = 0;
            int rc = drm_gem_prime_fd_to_handle(&drm, &file, 7, &handle);
            assert(rc == errors[fault]);
            if (!rc) {
                assert(cached && handle == 9 && mapped && buf.refs == 3);
                handle = 0;
                assert(!drm_gem_prime_fd_to_handle(&drm, &file, 7, &handle));
                assert(cached && handle == 9 && maps == 1 && buf.refs == 3);
                drm_gem_handle_delete(&file, handle);
            }
            assert(maps == (fault >= MAP) && unmaps == (fault > MAP));
            assert(!cached && !attached && !mapped && !gem.refs && buf.refs == 1);
            assert(!file.prime.lock && !drm.object_name_lock && !reservation.locked);
        }
    }
    puts("PASS PRIME 32 cycles of KMS, attach, map, GEM and handle insert failures, reuse and release");
    return 0;
}
