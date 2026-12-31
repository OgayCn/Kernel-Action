// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

typedef uint64_t u64, dma_addr_t;
typedef uint32_t u32;
#define PAGE_SHIFT 12
#define BIT_ULL(n) (UINT64_C(1) << (n))
#define MSM_BO_EXTBUF 0x40000000
#define DMA_BIDIRECTIONAL 0
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define DBG(...)
#define DRM_ERROR(...)
#define DRM_DEBUG(...)
#define SDE_ERROR(...)
#define SDE_DEBUG(...)
#define SDE_EVT32(...)
#define SDE_ERROR_PLANE(p, ...) ((void)(p))
#define SDE_DEBUG_PLANE(p, ...) ((void)(p))

struct scatterlist { u64 dma_address; unsigned int dma_length; };
struct sg_table { struct scatterlist *sgl; unsigned int nents, orig_nents; };
#define sg_dma_address(s) ((s)->dma_address)
#define sg_dma_len(s) ((s)->dma_length)
#define for_each_sgtable_dma_sg(t, s, i) \
    for ((i) = 0, (s) = (t)->sgl; (i) < (t)->nents; ++(i), ++(s))
struct kref { int refs; };
#define kref_get(k) do { assert((k)->refs > 0); ++(k)->refs; } while (0)
#define kref_put(k, release) do { \
    assert((k)->refs > 0); if (!--(k)->refs) release(k); \
} while (0)
struct msm_mmu;
struct msm_mmu_funcs {
    int (*map_dma_buf)(struct msm_mmu *, struct sg_table *, int, u32);
    void (*unmap_dma_buf)(struct msm_mmu *, struct sg_table *, int, u32);
    void (*destroy)(struct msm_mmu *);
    bool (*is_domain_secure)(struct msm_mmu *);
};
struct msm_mmu { const struct msm_mmu_funcs *funcs; };
struct platform_device { int removed; };
struct msm_smmu_client { int dev; };
struct msm_smmu {
    struct msm_mmu base;
    struct platform_device *client_dev;
    struct msm_smmu_client *client;
};
#define to_msm_smmu(m) container_of(m, struct msm_smmu, base)
#define msm_smmu_to_client(m) ((m)->client)
#define to_platform_device(p) (p)
#define platform_device_unregister(p) do { assert(!(p)->removed); ++(p)->removed; } while (0)
struct msm_gem_vma { u64 iova; };
struct msm_gem_address_space;
struct aspace_ops { void (*destroy)(struct msm_gem_address_space *); };
struct msm_gem_address_space {
    struct msm_mmu *mmu;
    struct kref kref;
    bool domain_attached, mm;
    const struct aspace_ops *ops;
};
static int maps, unmaps, mm_teardowns, frees;
static void *expected_free[2];
static bool map_failed;
static void kfree(void *ptr)
{
    assert(frees < 2 && ptr == expected_free[frees]);
    ++frees;
}
static void drm_mm_takedown(bool *mm)
{
    assert(*mm);
    *mm = false;
    ++mm_teardowns;
}
static int dma_map_sg_attrs(int dev, struct scatterlist *sg, int n, int dir, unsigned long attrs)
{
    assert(!attrs && dir == DMA_BIDIRECTIONAL);
    if (map_failed)
        return 0;
    ++maps;
    return n;
}
static void dma_unmap_sg(int dev, struct scatterlist *sg, int n, int dir)
{
    assert(dir == DMA_BIDIRECTIONAL && unmaps < maps);
    ++unmaps;
}
static bool ordinary(struct msm_mmu *mmu) { return false; }
#include "vma.inc"

/* Track API pairs separately from the VMA cache. The real put_iova is a
 * no-op and the last GEM reference releases the cached VMA.
 */
struct drm_gem_object {
    struct sg_table sgt;
    struct msm_gem_vma vma;
    int users;
};
static int gets_count, puts_count;
static int msm_gem_get_iova(struct drm_gem_object *obj, struct msm_gem_address_space *a, u64 *out)
{
    if (!obj->vma.iova) {
        int rc = smmu_aspace_map_vma(a, &obj->vma, &obj->sgt, 2, MSM_BO_EXTBUF);
        if (rc)
            return rc;
    }
    *out = obj->vma.iova;
    ++obj->users;
    ++gets_count;
    return 0;
}
static void msm_gem_put_iova(struct drm_gem_object *obj, struct msm_gem_address_space *a)
{
    assert(a && obj->vma.iova && obj->users > 0);
    --obj->users;
    ++puts_count;
}
struct drm_format_info { int num_planes; };
struct drm_framebuffer { struct drm_format_info *format; struct drm_gem_object *obj[4]; };
struct drm_plane_state { struct drm_framebuffer *fb; };
struct drm_plane { const struct drm_plane_helper_funcs *helper_private; };
struct sde_plane { struct drm_plane base; };
struct sde_plane_state {
    struct drm_plane_state base;
    struct msm_gem_address_space *aspace;
    bool defer_prepare_fb;
};
enum { SDE_DRM_FB_NON_SEC, SDE_DRM_FB_NON_SEC_DIR_TRANS, SDE_DRM_FB_SEC, SDE_DRM_FB_SEC_DIR_TRANS };
enum { MSM_SMMU_DOMAIN_UNSECURE, MSM_SMMU_DOMAIN_SECURE };
static struct sde_kms { struct msm_gem_address_space *aspace[2]; } display_kms;
#define _sde_plane_get_kms(p) (&display_kms)
#define sde_plane_get_property(...) SDE_DRM_FB_NON_SEC
#define to_sde_plane(p) container_of(p, struct sde_plane, base)
#define to_sde_plane_state(p) container_of(p, struct sde_plane_state, base)
struct sde_hw_fmt_layout { int placeholder; };
static struct drm_framebuffer *bad_layout;
static int sde_format_populate_layout(struct msm_gem_address_space *a, struct drm_framebuffer *fb,
                                      struct sde_hw_fmt_layout *layout)
{
    assert(a && a->domain_attached);
    for (int i = 0; i < fb->format->num_planes; ++i)
        assert(fb->obj[i]->users > 0 && fb->obj[i]->vma.iova);
    return fb == bad_layout ? -EINVAL : 0;
}
struct drm_plane_helper_funcs {
    int (*prepare_fb)(struct drm_plane *, struct drm_plane_state *);
    void (*cleanup_fb)(struct drm_plane *, struct drm_plane_state *);
    int (*begin_fb_access)(struct drm_plane *, struct drm_plane_state *);
    void (*end_fb_access)(struct drm_plane *, struct drm_plane_state *);
};
struct drm_atomic_commit {
    int n;
    struct drm_plane *planes[2];
    struct drm_plane_state *states[2];
};
struct drm_connector_state { void *writeback_job; };
struct drm_device;
#define for_each_new_connector_in_state(s, p, st, i) \
    for ((i) = 0, (p) = NULL, (st) = NULL; (p); ++(i))
#define for_each_new_plane_in_state(s, p, st, i) \
    for ((i) = 0; (i) < (s)->n && ((p) = (s)->planes[i], (st) = (s)->states[i]); ++(i))
#define drm_writeback_prepare_job(j) (-EINVAL)
#define drm_core_check_feature(...) false
#define drm_gem_plane_helper_prepare_fb(...) (-EINVAL)
#define WARN_ON_ONCE(x) assert(!(x))
#include "fb.inc"
static void late_prepare(struct sde_plane_state *pstate)
{
    struct msm_gem_address_space *aspace = pstate->aspace;
    struct drm_framebuffer *fb = pstate->base.fb;
    struct sde_plane *psde = NULL;
    int ret;
#include "late.inc"
}

static void check_table(struct msm_gem_address_space *a)
{
    const u64 end = BIT_ULL(32);
    struct scatterlist sg[] = {{end - 8192, 4096}, {end - 4096, 4096}};
    struct sg_table t = {sg, 2, 2};
    struct msm_gem_vma v = {0};
#define MAP(f) smmu_aspace_map_vma(a, &v, &t, 2, (f))
    a->domain_attached = false;
    assert(MAP(MSM_BO_EXTBUF) == -EINVAL);
    a->domain_attached = true;
    map_failed = true;
    assert(MAP(0) == -ENOMEM && !v.iova && a->kref.refs == 1);
    map_failed = false;
    t.nents = 0;
    assert(MAP(MSM_BO_EXTBUF) == -EINVAL);
    t.nents = 1;
    assert(MAP(MSM_BO_EXTBUF) == -ERANGE); /* orig_nents would falsely pass */
    t.nents = 2;
    --sg[1].dma_length;
    assert(MAP(MSM_BO_EXTBUF) == -ERANGE);
    ++sg[1].dma_length;
    ++sg[1].dma_address;
    assert(MAP(MSM_BO_EXTBUF) == -ERANGE); /* gap */
    ++sg[0].dma_address;
    assert(MAP(MSM_BO_EXTBUF) == -ERANGE); /* one byte past 32 bits */
    --sg[0].dma_address;
    --sg[1].dma_address;
    assert(!v.iova && a->kref.refs == 1 && !maps && !unmaps);
    assert(!MAP(MSM_BO_EXTBUF) && v.iova == end - 8192 && a->kref.refs == 2);
    smmu_aspace_unmap_vma(a, &v, &t, MSM_BO_EXTBUF);
    smmu_aspace_unmap_vma(a, &v, &t, MSM_BO_EXTBUF);
    assert(!v.iova && a->kref.refs == 1 && !maps && !unmaps);
    sg[0].dma_address = 0;
    sg[1].dma_address = 4096;
    assert(MAP(MSM_BO_EXTBUF) == -ERANGE && !maps && !unmaps);
    assert(MAP(0) == -ERANGE && maps == 1 && unmaps == 1);
    assert(!v.iova && a->kref.refs == 1);
#undef MAP
}

static void check_planes(struct msm_gem_address_space *a)
{
    const struct drm_plane_helper_funcs ops = {sde_plane_prepare_fb, sde_plane_cleanup_fb};
    struct sde_plane p[2] = {{{&ops}}, {{&ops}}};
    struct scatterlist sg[4];
    struct drm_gem_object bo[4] = {0};
    struct drm_format_info single = {1}, multi = {4};
    struct drm_framebuffer fb[] = {{&single, {bo}}, {&multi, {bo, bo+1, bo+2, bo+3}}};
    struct sde_plane_state ps[2] = {{{fb}}, {{fb+1}}};
    struct drm_atomic_commit c = {2, {&p[0].base, &p[1].base}, {&ps[0].base, &ps[1].base}};
    for (int i = 0; i < 4; ++i) {
        sg[i] = (struct scatterlist){0x100000 + i * 8192, 8192};
        bo[i].sgt = (struct sg_table){sg + i, 1, 2};
    }
    display_kms.aspace[0] = NULL;
    assert(drm_atomic_helper_prepare_planes(NULL, &c) == -EINVAL && !gets_count);
    display_kms.aspace[0] = a;
    for (int i = 0; i < 4; ++i) {
        sg[i].dma_length = 4096;
        assert(drm_atomic_helper_prepare_planes(NULL, &c) == -ERANGE);
        assert(gets_count == puts_count && a->kref.refs == 1 + i);
        sg[i].dma_length = 8192;
    }
    bad_layout = fb + 1;
    assert(drm_atomic_helper_prepare_planes(NULL, &c) == -EINVAL);
    assert(gets_count == puts_count && a->kref.refs == 5);
    bad_layout = NULL;
    for (int i = 0; i < 32; ++i) {
        assert(!drm_atomic_helper_prepare_planes(NULL, &c));
        assert(bo[0].users == 2 && gets_count == puts_count + 5 && a->kref.refs == 5);
        drm_atomic_helper_unprepare_planes(NULL, &c);
        assert(gets_count == puts_count);
    }
    /* Aborting a deferred commit must not put an unprepared frame. */
    a->domain_attached = false;
    assert(!drm_atomic_helper_prepare_planes(NULL, &c));
    assert(ps[0].defer_prepare_fb && ps[1].defer_prepare_fb && gets_count == puts_count);
    drm_atomic_helper_unprepare_planes(NULL, &c);
    assert(!drm_atomic_helper_prepare_planes(NULL, &c));
    a->domain_attached = true;
    smmu_aspace_unmap_vma(a, &bo[3].vma, &bo[3].sgt, MSM_BO_EXTBUF);
    sg[3].dma_length = 4096;
    late_prepare(ps);
    late_prepare(ps + 1);
    assert(!ps[0].defer_prepare_fb && ps[1].defer_prepare_fb && gets_count == puts_count + 1);
    drm_atomic_helper_unprepare_planes(NULL, &c);
    assert(gets_count == puts_count);
    for (int i = 0; i < 4; ++i) {
        assert(!bo[i].users);
        smmu_aspace_unmap_vma(a, &bo[i].vma, &bo[i].sgt, MSM_BO_EXTBUF);
    }
    assert(a->kref.refs == 1 && maps == 1 && unmaps == 1);
}

int main(void)
{
    const struct msm_mmu_funcs f = {msm_smmu_map_dma_buf, msm_smmu_unmap_dma_buf,
                                    msm_smmu_destroy, ordinary};
    const struct aspace_ops sde_ops = {smmu_aspace_destroy}, gpu_ops = {iommu_aspace_destroy};
    struct msm_smmu_client client = {0};
    struct platform_device dev = {0};
    struct msm_smmu smmu = {{&f}, &dev, &client};
    struct msm_gem_address_space a = {&smmu.base, {1}, true, false, &sde_ops};
    expected_free[0] = &smmu;
    expected_free[1] = &a;
    check_table(&a);
    check_planes(&a);
    assert(!frees && !dev.removed);
    msm_gem_address_space_put(&a);
    assert(frees == 2 && dev.removed == 1 && !mm_teardowns);
    struct msm_gem_address_space gpu = {NULL, {1}, true, true, &gpu_ops};
    frees = 0;
    expected_free[0] = &gpu;
    msm_gem_address_space_put(&gpu);
    assert(frees == 1 && mm_teardowns == 1);
    printf("PASS scanout: %d BO pairs, DMA extents, two-plane rollback, late prepare and teardown\n", gets_count);
    return 0;
}
