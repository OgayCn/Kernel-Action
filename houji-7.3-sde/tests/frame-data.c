// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t u32, __u32;
typedef uint8_t u8;
struct kref { int n; };
#include "frame-types.inc"

#define __user
#define BIT(n) (1UL << (n))
#define container_of(p,t,m) ((t *)((char *)(p) - offsetof(t,m)))
#define IS_ERR_OR_NULL(p) (!(p) || (uintptr_t)(p) >= (uintptr_t)-4095)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define DRM_EVENT_FRAME_DATA 9
#define SDE_FRAME_DATA_MAX_PLANES 2
#define to_msm_bo(p) ((struct msm_gem_object *)(p))
#define to_sde_crtc(p) ((struct sde_crtc *)(p))
#define spin_lock(p) do { assert(!*(p)); *(p) = true; } while (0)
#define spin_unlock(p) do { assert(*(p)); *(p) = false; } while (0)
#define drm_for_each_plane_mask(p, d, m) for ((p) = &plane0; (p); (p) = NULL)
#define copy_from_user(d,s,n) (copy_fail ? 1 : (memcpy(d,s,n), 0))
#define kzalloc(n,gfp) alloc_buf(n)

struct drm_crtc { int dev, state; };
struct sde_crtc_state { int unused; } state;
struct drm_plane { int unused; } plane0;
struct sde_crtc {
    struct drm_crtc base;
    struct sde_frame_data frame_data;
    bool frame_data_lock;
    int play_count;
    struct { int frame_count; } fps_info;
} c;
struct sde_drm_frame_data_packet { int commit_count, frame_count, plane_frame_data[2]; };
struct drm_gem_object { size_t size; };
struct msm_gem_object { struct drm_gem_object base; void *aspace; };
struct drm_framebuffer { struct msm_gem_object bo; int refs; } fb[5];
static _Alignas(256) u8 pages[5][4096];
static int live, iovas, maps, notify, alloc_fail, missing, fail_iova, fail_map;
static bool clear_during_read, copy_fail;
static struct sde_drm_frame_data_buf last;

static void kref_init(struct kref *k) { k->n = 1; }
static void kref_get(struct kref *k) { assert(k->n > 0); ++k->n; }
static void kref_put(struct kref *k, void (*release)(struct kref *))
{
    assert(k->n > 0);
    if (!--k->n) release(k);
}
static void *alloc_buf(size_t n)
{
    assert(!c.frame_data_lock);
    if (alloc_fail) return NULL;
    ++live;
    return calloc(1,n);
}
static void kfree(void *p) { assert(live > 0 && !c.frame_data_lock); --live; free(p); }
static struct drm_framebuffer *drm_framebuffer_lookup(int dev, void *file, u32 id)
{
    assert(!c.frame_data_lock && dev == 1 && !file);
    if (id >= 5 || !id) return NULL;
    ++fb[id].refs;
    return fb+id;
}
static void drm_framebuffer_put(struct drm_framebuffer *f)
{
    assert(!c.frame_data_lock && f->refs > 0);
    --f->refs;
}
static struct drm_gem_object *msm_framebuffer_bo(struct drm_framebuffer *f, int index)
{
    assert(!index && f->refs > 0);
    return f == fb+missing ? NULL : &f->bo.base;
}
static int msm_gem_get_iova(struct drm_gem_object *g, void *as, uint64_t *out)
{
    assert(!c.frame_data_lock && as == &c);
    if (g == &fb[fail_iova].bo.base) return -EIO;
    ++iovas;
    *out = UINT64_C(0x100000001);
    return 0;
}
static void msm_gem_put_iova(struct drm_gem_object *g, void *as)
{
    assert(!c.frame_data_lock && g && as == &c && iovas > 0);
    --iovas;
}
static void *msm_gem_get_vaddr(struct drm_gem_object *g)
{
    if (g == &fb[fail_map].bo.base) return (void *)(intptr_t)-EBUSY;
    for (int i = 1; i < 5; ++i) if (g == &fb[i].bo.base) {
        ++maps;
        return pages[i]+1;
    }
    abort();
}
static void msm_gem_put_vaddr(struct drm_gem_object *g)
{
    assert(!c.frame_data_lock && g && maps > 0);
    --maps;
}
static void sde_plane_get_frame_data(struct drm_plane *p, int *out);
static void sde_crtc_event_notify(struct drm_crtc *crtc, int type, struct sde_drm_frame_data_buf *e, size_t len)
{
    assert(!c.frame_data_lock && crtc == &c.base && type == DRM_EVENT_FRAME_DATA && len == sizeof(*e));
    assert(e->fd && e->fd < 5 && fb[e->fd].refs > 0 && e->offset == 255 && !e->status);
    last = *e;
    ++notify;
}
#include "frame-code.inc"

static void sde_plane_get_frame_data(struct drm_plane *p, int *out)
{
    assert(!c.frame_data_lock && p == &plane0);
    if (clear_during_read) {
        sde_crtc_clear_frame_data(&c);
        assert(!c.frame_data.cnt && live == 1 && maps == 1 && iovas == 1);
    }
    *out = 77;
}

static void verify(int n)
{
    assert(live == n && maps == n && iovas == n && c.frame_data.cnt == (u32)n && !c.frame_data_lock);
    int refs = 0;
    for (int i = 0; i < 5; ++i) refs += fb[i].refs;
    assert(refs == n);
}
static int apply(u32 count, u32 first, u32 second)
{
    struct sde_drm_frame_data_buffers_ctrl ctl = {count, {first,second,3}};
    return _sde_crtc_set_frame_data_buffers(&c.base, &state, &ctl);
}
int main(void)
{
    c.base.dev = c.base.state = 1;
    for (int i = 1; i < 5; ++i) {
        fb[i].bo.base.size = 4096;
        fb[i].bo.aspace = &c;
    }
    for (int round = 1; round <= 32; ++round) {
        c.play_count = round;
        assert(!apply(1,1,0));
        verify(1);
        copy_fail = true;
        assert(apply(2,2,3) == -EFAULT);
        copy_fail = false;
        alloc_fail = 1;
        assert(apply(2,2,3) == -ENOMEM);
        alloc_fail = 0;
        assert(apply(2,2,0) == -EINVAL);
        missing = 3;
        assert(apply(2,2,3) == -EINVAL);
        missing = 0;
        fb[3].bo.base.size = 255;
        assert(apply(2,2,3) == -EINVAL);
        fb[3].bo.base.size = 4096;
        fb[3].bo.aspace = NULL;
        assert(apply(2,2,3) == -ENODEV);
        fb[3].bo.aspace = &c;
        fail_iova = 3;
        assert(apply(2,2,3) == -EIO);
        fail_iova = 0;
        fail_map = 3;
        assert(apply(2,2,3) == -EBUSY);
        fail_map = 0;
        verify(1);
        assert(!apply(2,2,3));
        assert(apply(1,4,0) == -ENOSPC);
        verify(3);
        for (int i = 0; i < 5; ++i) {
            sde_crtc_get_frame_data(&c.base);
            assert(last.fd == (u32)(i % 3 + 1));
            struct sde_drm_frame_data_packet packet;
            memcpy(&packet,pages[last.fd]+256,sizeof(packet));
            assert(packet.commit_count == round && packet.plane_frame_data[0] == 77);
        }
        clear_during_read = true;
        sde_crtc_get_frame_data(&c.base);
        clear_during_read = false;
        assert(last.fd == 3 && !c.frame_data.idx);
        verify(0);
        sde_crtc_get_frame_data(&c.base);
        assert(notify == 6 * round);
        assert(!apply(1,4,0) && !apply(0,0,0));
        verify(0);
    }
    puts("PASS frame data: 32 rounds of partial failures, retry, notification, concurrent clear and reuse");
    return 0;
}
