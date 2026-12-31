// SPDX-License-Identifier: GPL-2.0-only
/* Reference tracking for the driver's actual collector and CPU PREP. */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include "resv.inc"

#define MSM_PREP_WRITE 2
#define MSM_PREP_NOSYNC 4
#define IS_ERR_OR_NULL(o) (!(o) || (intptr_t)(o) < 0)
#define PTR_ERR(o) ((intptr_t)(o))
#define to_sde_plane_state(s) (s)
typedef long ktime_t;
struct dma_fence { int refs, mask; struct dma_fence *a, *b; };
struct dma_fence_chain { struct dma_fence base; };
struct dma_resv { struct dma_fence *dep; enum dma_resv_usage kind; };
struct drm_gem_object { struct dma_resv *resv; };
struct fmt { unsigned num_planes; };
struct drm_framebuffer { struct fmt *format; struct drm_gem_object *objects[4]; };
struct drm_plane_state { struct drm_framebuffer *fb; struct dma_fence *fence, *input_fence; };

static int calls, allocs, live, fail_alloc, fail_get;
static enum dma_resv_usage expected;
static struct dma_fence *dma_fence_get(struct dma_fence *f)
{
	if (f)
		assert(f->refs++ > 0);
	return f;
}
static void dma_fence_put(struct dma_fence *f)
{
	if (!f)
		return;
	assert(f->refs > 0);
	if (!--f->refs) {
		assert(f->a && f->b && live > 0);
		dma_fence_put(f->a);
		dma_fence_put(f->b);
		live--;
		free(f);
	}
}
static struct dma_fence_chain *dma_fence_chain_alloc(void)
{
	if (++allocs == fail_alloc)
		return NULL;
	live++;
	return calloc(1, sizeof(struct dma_fence_chain));
}
static void dma_fence_chain_init(struct dma_fence_chain *chain,
				struct dma_fence *prev, struct dma_fence *dep, uint64_t seq)
{
	assert(chain && prev && dep && seq);
	chain->base = (struct dma_fence){1, prev->mask | dep->mask, prev, dep};
}
static int dma_resv_get_singleton(struct dma_resv *resv, enum dma_resv_usage usage,
				  struct dma_fence **out)
{
	assert(resv && usage == expected);
	if (++calls == fail_get)
		return -EIO;
	*out = usage >= resv->kind ? dma_fence_get(resv->dep) : NULL;
	return 0;
}
static struct drm_gem_object *msm_framebuffer_bo(struct drm_framebuffer *fb, int i)
{
	assert(i >= 0 && i < 4);
	return fb->objects[i];
}
static unsigned long timeout_to_jiffies(ktime_t *t) { return *t; }
static unsigned long remaining;
static long wait_result;
static long dma_resv_wait_timeout(struct dma_resv *r, enum dma_resv_usage usage,
				   bool intr, unsigned long ticks)
{
	assert(r && intr && usage == expected && ticks == remaining);
	return wait_result;
}
#include "fences.inc"

static void exercise(int flags, int kinds, int get_error, int alloc_error, int special)
{
	struct dma_fence signals[6] = {0};
	struct dma_resv resv[4];
	struct drm_gem_object objects[4];
	struct fmt fmt = {4};
	struct drm_framebuffer fb = { .format = &fmt };
	struct drm_plane_state state = { .fb = &fb };
	int mask = 0;
	for (int i = 0; i < 6; ++i)
		signals[i] = (struct dma_fence){ .refs = 1, .mask = 1 << i };
	if (flags & 1) {
		state.fence = dma_fence_get(&signals[4]);
		mask = signals[4].mask;
	}
	if (flags & 2)
		state.input_fence = &signals[5];
	expected = flags ? DMA_RESV_USAGE_KERNEL : DMA_RESV_USAGE_WRITE;
	for (int i = 0; i < 4; i++) {
		int kind = kinds % 3;
		kinds /= 3;
		resv[i].dep = kind ? &signals[special == 1 ? 0 : i] : NULL;
		resv[i].kind = kind == 1 ? DMA_RESV_USAGE_KERNEL : DMA_RESV_USAGE_WRITE;
		if (kind && expected >= resv[i].kind)
			mask |= resv[i].dep->mask;
		objects[i].resv = &resv[i];
		fb.objects[i] = &objects[i];
	}
	if (special == 2)
		fb.objects[3] = NULL;
	if (special == 3)
		fb.objects[3] = (void *)(intptr_t)-EFAULT;
	if (special == 4)
		state.fb = NULL;
	struct dma_fence *prior = state.fence;
	fail_get = get_error;
	fail_alloc = alloc_error;
	calls = allocs = 0;
	int rc = msm_atomic_collect_fences(&state);
	if (get_error || alloc_error || special >= 2) {
		assert(rc == (get_error ? -EIO : alloc_error ? -ENOMEM :
		       special == 2 ? -EINVAL : special == 3 ? -EFAULT : 0));
		assert(state.fence == prior && !live);
		if (special == 4)
			assert(!calls);
	} else {
		assert(!rc && calls == 4);
		assert((state.fence ? state.fence->mask : 0) == mask);
		if (special == 1 && !flags)
			assert(!allocs);
	}
	assert(state.input_fence == (flags & 2 ? &signals[5] : NULL));
	dma_fence_put(state.fence);
	assert(!live);
	for (int i = 0; i < 6; ++i)
		assert(signals[i].refs == 1);
}

int main(void)
{
	for (int flags = 0; flags < 4; ++flags) {
		for (int map = 0; map < 81; ++map)
			exercise(flags, map, 0, 0, 0);
		for (int plane = 1; plane <= 4; ++plane)
			exercise(flags, 40, plane, 0, 0);
		for (int chain = 1; chain <= 3 + (flags & 1); ++chain)
			exercise(flags, 40, 0, chain, 0);
		for (int special = 1; special <= 4; ++special)
			exercise(flags, 40, 0, 0, special);
	}
	puts("PASS 324 four-plane dependency sets, 30 lookup/allocation failures, aliases and missing FBs");
	struct dma_resv resv = {0};
	struct drm_gem_object obj = {&resv};
	ktime_t end = 11;
	for (int op = 1; op < 8; op++) {
		expected = (op & MSM_PREP_WRITE) ? DMA_RESV_USAGE_READ : DMA_RESV_USAGE_WRITE;
		remaining = op & MSM_PREP_NOSYNC ? 0 : end;
		wait_result = 0;
		assert(msm_gem_cpu_prep(&obj, op, &end) == (remaining ? -ETIMEDOUT : -EBUSY));
		wait_result = 1;
		assert(!msm_gem_cpu_prep(&obj, op, &end));
		wait_result = -EINTR;
		assert(msm_gem_cpu_prep(&obj, op, &end) == -EINTR);
	}
	puts("PASS CPU PREP waits for writers when reading and for both readers and writers when writing");
	return 0;
}
