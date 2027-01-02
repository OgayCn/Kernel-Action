// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#define EINVAL 22
#define ERESTARTSYS 512
#define EBADF 9
#define ETIMEDOUT 110
#define SPEC_FENCE_FLAG_FENCE_ARRAY 16
#define test_bit(n, p) (!!(*(p) & (1ul << (n))))
#define SDE_ERROR(...)
#define SDE_INFO(...)
#define SDE_ERROR_PLANE(...)
#define SDE_DEBUG_PLANE(...)
#define SDE_EVT32(...)
#define SDE_EVT32_VERBOSE(...) ((void)prefix)
#define sde_fence_dump(f) ((void)(f))
#define sde_fence_dump_user_fds_info(f) ((void)(f))
#define sde_kms_timeline_status(d) (++timeouts)
#define sde_sync_get_name_prefix(f) (0u)
#define msecs_to_jiffies(t) (t)
#define dma_fence_lock_irqsave(f, flags) ((flags) = 0)
#define dma_fence_unlock_irqrestore(f, flags) ((void)(flags))
#define dma_fence_is_signaled(f) ((f)->done)
#define dma_fence_is_signaled_locked(f) dma_fence_is_signaled(f)
#define ktime_get() now
#define ktime_add_ns(a, b) ((a)+(b))
#define ktime_sub(a,b) ((a)-(b))
#define ktime_compare(a,b) ((a)-(b))
#define ktime_set(a,b) (0)
#define ktime_to_ms(t) ((t)/1000000)
#define to_sde_crtc_state(s) (s)
#define to_sde_plane_state(s) (s)
#define to_sde_plane(p) (&(p)->sde)
#define sde_crtc_get_msm_mode(s) (&(s)->mode)
#define msm_is_mode_seamless_poms(m) ((m)->seamless)
#define _sde_plane_get_input_hw_fence(p) ((p)->hw)
#define drm_atomic_crtc_for_each_plane(p,c) \
    for ((p)=(c)->planes; (p)<(c)->planes+(c)->count; ++(p))

typedef long long ktime_t;
typedef unsigned int u32;
struct dma_fence { int error, waits; bool done, restart, stall; unsigned long flags; };
struct sde_plane { bool is_error; };
struct sde_plane_state { struct dma_fence *input_fence; };
struct drm_plane { struct sde_plane sde; struct sde_plane_state *state; struct dma_fence *hw; };
struct msm_display_mode { bool seamless; };
struct state { struct msm_display_mode mode; ktime_t input_fence_timeout_ns; };
struct drm_crtc { struct state *state; struct drm_plane *planes; int count, result, calls; };
static ktime_t now;
static int timeouts, failures, reports, stuck;

static long dma_fence_wait_timeout(struct dma_fence *f, bool intr, long ms)
{
    assert(intr && ms >= 0);
    ++f->waits;
    if (!ms || f->stall) {
        now += ms*1000000;
        return 0;
    }
    now += 1000000;
    if (f->restart && f->waits == 1)
        return -ERESTARTSYS;
    f->done = true;
    return ms;
}

static void sde_crtc_sw_fence_error_handle(struct drm_crtc *c, int err)
{
    ++c->calls;
    c->result = err;
}
#include "input-status.inc"

static void run(int a, int b, int d, int expected, int mask, int bits)
{
    int errors[] = {a,b,d};
    struct dma_fence f[3] = {0};
    struct sde_plane_state s[3] = {0};
    struct drm_plane p[3] = {0};
    struct state st = {.input_fence_timeout_ns=10000000};
    struct drm_crtc c = {&st,p,3,0,0};
    for (int i=0;i<3;i++) {
        f[i].error = errors[i];
        f[i].done = mask & (1<<i);
        f[i].restart = bits & (1<<i);
        p[i].state = &s[i];
        if (errors[i] != 1) s[i].input_fence = &f[i];
    }
    assert(!_sde_crtc_fences_wait_list(&c,false,NULL,0));
    ++reports;
    if (c.calls != 1 || c.result != expected) {
        if (failures < 3)
            printf("errors %d %d %d, ready=%d retry=%d: expected %d got %d\n",
                   a,b,d,mask,bits,expected,c.result);
        ++failures;
    }
    for (int i=0;i<3;i++) {
        assert(f[i].waits == (errors[i]==1 || (mask & (1<<i)) ? 0 :
                              (bits & (1<<i)) ? 2 : 1));
        if (p[i].sde.is_error) ++stuck;
    }
}

int main(void)
{
    /* 1 = no input fence. Other values are producer errors or success. */
    int v[] = {0, -5, -2, 1};
    for (int a=0;a<4;a++) for (int b=0;b<4;b++) for (int d=0;d<4;d++)
        for (int mask=0;mask<8;mask++) for (int r=0;r<8;r++)
            run(v[a],v[b],v[d],v[a]<0?v[a]:v[b]<0?v[b]:v[d]<0?v[d]:0,mask,r);
    if (failures || stuck) {
        printf("FAIL %d status mismatches, %d stale plane flags over %d submissions\n",
               failures,stuck,reports);
        return 1;
    }
    struct dma_fence f[] = {{.stall=true,.error=-5},{.done=true,.error=-2},{0}};
    struct sde_plane_state s[] = {{f},{f+1},{f+2}};
    struct drm_plane p[3] = {0};
    struct state st = {.input_fence_timeout_ns=10000000};
    struct drm_crtc c = {&st,p,3,0,0};
    for (int i=0;i<3;i++) p[i].state = s+i;
    now = 0;
    assert(!_sde_crtc_fences_wait_list(&c,false,NULL,0));
    assert(c.result == -2 && timeouts == 2 && now == 10000000);
    assert(!f[0].done && !f[2].done && !f[1].waits);
    int err = 55;
    assert(!sde_sync_wait(f,0,&err) && !err);
    assert(sde_sync_wait(f+1,0,NULL)>0);
    assert(sde_sync_wait(NULL,1,&err) == -EINVAL);
    f[0] = (struct dma_fence){.done=true,.flags=1ul<<16,.error=-EINVAL};
    assert(sde_sync_wait(f,0,&err)==-EBADF && err==-EINVAL);
    f[0] = (struct dma_fence){0};
    p[0].hw = p[1].hw = f;
    p[2].hw = f+2;
    s[1].input_fence = f;
    f[2] = (struct dma_fence){.error=-5};
    struct dma_fence *list[2] = {NULL,NULL};
    assert(_sde_crtc_fences_wait_list(&c,true,list,1)==1);
    assert(list[0]==f && !list[1] && c.result==-5 && f[2].waits==1 && !f[0].waits);
    st.mode.seamless = true;
    assert(!_sde_crtc_fences_wait_list(&c,true,list,1) && c.result==-5);
    assert(f[0].waits==1);
    printf("PASS private SDE input status: %d mixes, timeout, zero budget, array, fallback\n",reports);
    return 0;
}
