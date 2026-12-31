// SPDX-License-Identifier: GPL-2.0-only
/* Use Linux UAPI structs and fake ioctls. Exercise failures that VKMS
 * cannot produce reliably. No devices, threads or real fds.
 */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <linux/sync_file.h>
#if __has_include(<libdrm/drm.h>)
#include <libdrm/drm.h>
#include <libdrm/drm_fourcc.h>
#else
#include <drm/drm.h>
#include <drm/drm_fourcc.h>
#endif

enum scenario {
	GOOD, RANGE, COUNT, FORMATS, NO_PRIMARY, NO_XR24, WRONG_CRTC, BAD_ENUM,
	PROP_MISSING, PROP_DUP, BUSY, BAD_SIZE, CREATE_FAIL, TEST_FAIL, SET_FAIL, RELEASE_FAIL,
	UPDATE_FAIL, NO_FENCE, INTERRUPTED, EXPIRED, TIMEOUT, HANGUP, POLL_FAIL, INFO_FAIL,
	EXTRA_CHILD, FENCE_ERROR, CHILD_ERROR, NO_TS, CLOSE_FAIL, CASES
};
static enum scenario test;
static int creates, tests, sets, destroys, flips, polls, queries, closes;
static double now(void) { return test == EXPIRED ? 2.5 : 1.0; }
static void say(const char *fmt, ...) { (void)fmt; }
static int stub_ioctl(int fd, unsigned long request, void *arg);
static int stub_poll(struct pollfd *p, int n, int ms);
static int stub_close(int fd);
#define ioctl stub_ioctl
#define poll stub_poll
#define close stub_close
#include "../diag/kms-atomic.h"
#undef close
#undef poll
#undef ioctl

/* IDs intentionally differ from array offsets. The first plane is an
 * overlay. The CRTC at index 2 must be matched against bit 2, not its ID. */
enum { DRM_FD = 9, FENCE_FD = 11, PRIMARY = 82, OVERLAY = 83,
       DISPLAY = 223, CONNECTOR = 41, MODE = 63 };
static const char *const names[] = {
	"type", "CRTC_ID", "FB_ID", "SRC_X", "SRC_Y", "SRC_W", "SRC_H",
	"CRTC_X", "CRTC_Y", "CRTC_W", "CRTC_H", "MODE_ID", "ACTIVE", "OUT_FENCE_PTR"
};

static int props(struct drm_mode_obj_get_properties *p)
{
	uint32_t *key = (void *)(uintptr_t)p->props_ptr;
	uint64_t *value = (void *)(uintptr_t)p->prop_values_ptr;
	assert(p->count_props >= 11);
	memset(value, 0, 11 * sizeof(*value));
	if (p->obj_type == DRM_MODE_OBJECT_CRTC) {
		assert(p->obj_id == DISPLAY);
		key[0] = 113;
		key[1] = 112;
		key[2] = 111;
		key[3] = 113;
		p->count_props = test == PROP_MISSING ? 2 : test == PROP_DUP ? 4 : 3;
	} else if (p->obj_type == DRM_MODE_OBJECT_CONNECTOR) {
		assert(p->obj_id == CONNECTOR);
		key[0] = 101;
		value[0] = test == BUSY ? 231 : 0;
		p->count_props = 1;
	} else {
		assert(p->obj_type == DRM_MODE_OBJECT_PLANE);
		assert(p->obj_id == PRIMARY || p->obj_id == OVERLAY);
		for (int i = 0; i < 11; i++)
			key[i] = 110 - i;
		value[10] = p->obj_id == PRIMARY && test != NO_PRIMARY ? 1 : 0;
		p->count_props = 11;
	}
	return 0;
}

static int commit(struct drm_mode_atomic *a)
{
	uint32_t *obj = (void *)(uintptr_t)a->objs_ptr;
	uint32_t *cnt = (void *)(uintptr_t)a->count_props_ptr;
	uint32_t *key = (void *)(uintptr_t)a->props_ptr;
	uint64_t *v = (void *)(uintptr_t)a->prop_values_ptr;

	if (a->count_objs == 3) {
		const uint32_t keys[] = { 101, 111, 112, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110 };
		const uint64_t values[] = { DISPLAY, MODE, 1, DISPLAY, 608, 0, 0,
					    1200 << 16, 2670 << 16, 0, 0, 1200, 2670 };
		assert(creates == 1 && !sets && !destroys && !a->user_data);
		assert(obj[0] == CONNECTOR && obj[1] == DISPLAY && obj[2] == PRIMARY);
		assert(cnt[0] == 1 && cnt[1] == 2 && cnt[2] == 10);
		assert(!memcmp(keys, key, sizeof(keys)) && !memcmp(values, v, sizeof(values)));
		if (a->flags & DRM_MODE_ATOMIC_TEST_ONLY) {
			assert(a->flags == (DRM_MODE_ATOMIC_ALLOW_MODESET | DRM_MODE_ATOMIC_TEST_ONLY));
			assert(++tests == 1);
			return test == TEST_FAIL ? -1 : 0;
		}
		assert(a->flags == DRM_MODE_ATOMIC_ALLOW_MODESET && tests == 1);
		sets++;
		return test == SET_FAIL ? -1 : 0;
	}
	assert(a->count_objs == 2 && ++flips == 1 && sets == 1 && destroys == 1);
	assert(a->flags == (DRM_MODE_ATOMIC_NONBLOCK | DRM_MODE_PAGE_FLIP_EVENT));
	assert(obj[0] == PRIMARY && obj[1] == DISPLAY && cnt[0] == 1 && cnt[1] == 1);
	assert(key[0] == 102 && key[1] == 113 && v[0] == 609 && a->user_data == 241);
	int32_t *slot = (void *)(uintptr_t)v[1];
	assert(*slot == -1);
	if (test == UPDATE_FAIL)
		return -1;
	if (test != NO_FENCE)
		*slot = FENCE_FD;
	return 0;
}

static int stub_ioctl(int fd, unsigned long request, void *arg)
{
	if (request == SYNC_IOC_FILE_INFO) {
		struct sync_file_info *info = arg;
		struct sync_fence_info *child = (void *)(uintptr_t)info->sync_fence_info;
		assert(fd == FENCE_FD && polls > 0 && !closes && ++queries == 1);
		assert(info->num_fences == 1 && child);
		info->num_fences = test == EXTRA_CHILD ? 2 : 1;
		info->status = test == FENCE_ERROR ? -EIO : 1;
		child->status = test == CHILD_ERROR ? -EIO : 1;
		child->timestamp_ns = test == NO_TS ? 0 : 1002345678;
		return test == INFO_FAIL ? -1 : 0;
	}
	assert(fd == DRM_FD);
	switch (request) {
	case DRM_IOCTL_MODE_GETPLANERESOURCES: {
		struct drm_mode_get_plane_res *p = arg;
		uint32_t *planes = (void *)(uintptr_t)p->plane_id_ptr;
		assert(p->count_planes >= 2);
		planes[0] = OVERLAY;
		planes[1] = PRIMARY;
		p->count_planes = test == COUNT ? p->count_planes + 1 : 2;
		return 0;
	}
	case DRM_IOCTL_MODE_GETPLANE: {
		struct drm_mode_get_plane *p = arg;
		uint32_t *fmt = (void *)(uintptr_t)p->format_type_ptr;
		assert(p->count_format_types >= 2);
		p->possible_crtcs = test == WRONG_CRTC ? 2 : 4;
		fmt[0] = DRM_FORMAT_RGB565;
		fmt[1] = test == NO_XR24 ? DRM_FORMAT_ARGB8888 : DRM_FORMAT_XRGB8888;
		p->count_format_types = test == FORMATS ? p->count_format_types + 1 : 2;
		return 0;
	}
	case DRM_IOCTL_MODE_OBJ_GETPROPERTIES:
		return props(arg);
	case DRM_IOCTL_MODE_GETPROPERTY: {
		struct drm_mode_get_property *p = arg;
		assert(p->prop_id >= 100 && p->prop_id <= 113);
		strcpy(p->name, names[p->prop_id - 100]);
		if (p->enum_blob_ptr) {
			struct drm_mode_property_enum *q = (void *)(uintptr_t)p->enum_blob_ptr;
			assert(p->prop_id == 100 && p->count_enum_blobs >= 2);
			p->flags = DRM_MODE_PROP_ENUM;
			q[0].value = 1;
			strcpy(q[0].name, "Primary");
			q[1].value = 0;
			strcpy(q[1].name, "Overlay");
			p->count_enum_blobs = test == BAD_ENUM ? p->count_enum_blobs + 1 : 2;
		}
		return 0;
	}
	case DRM_IOCTL_MODE_CREATEPROPBLOB: {
		struct drm_mode_create_blob *b = arg;
		struct drm_mode_modeinfo *mode = (void *)(uintptr_t)b->data;
		assert(++creates == 1 && b->length == sizeof(*mode));
		assert(mode->hdisplay == 1200 && mode->vdisplay == 2670);
		if (test == CREATE_FAIL)
			return -1;
		b->blob_id = MODE;
		return 0;
	}
	case DRM_IOCTL_MODE_ATOMIC:
		return commit(arg);
	case DRM_IOCTL_MODE_DESTROYPROPBLOB:
		assert(((struct drm_mode_destroy_blob *)arg)->blob_id == MODE);
		assert(++destroys == 1 && tests == 1);
		return test == RELEASE_FAIL ? -1 : 0;
	default:
		abort();
	}
}

static int stub_poll(struct pollfd *p, int n, int ms)
{
	assert(p->fd == FENCE_FD && p->events == POLLIN && n == 1 && ms == 1000);
	assert(++polls <= 2 && !closes && !queries);
	if (test == INTERRUPTED && polls == 1) {
		errno = EINTR;
		return -1;
	}
	errno = EIO;
	p->revents = test == HANGUP ? POLLIN | POLLHUP : POLLIN;
	return test == POLL_FAIL ? -1 : test == TIMEOUT ? 0 : 1;
}

static int stub_close(int fd)
{
	assert(fd == FENCE_FD && ++closes == 1);
	return test == CLOSE_FAIL ? -1 : 0;
}

int main(void)
{
	for (test = GOOD; test < CASES; test++) {
		struct drm_mode_crtc s = { .crtc_id = DISPLAY, .fb_id = 608 };
		struct drm_mode_crtc_page_flip f = { .fb_id = 609, .user_data = 241 };
		int mode_ok = test == GOOD || test >= UPDATE_FAIL;
		int ok = test == GOOD || test == INTERRUPTED;
		s.mode.hdisplay = test == BAD_SIZE ? 1080 : 1200;
		s.mode.vdisplay = 2670;
		screen = (struct atomic_display){ 0 };
		creates = tests = sets = destroys = flips = polls = queries = closes = 0;
		assert(atomic_mode(DRM_FD, test == RANGE ? 32 : 2, CONNECTOR, &s) == !mode_ok);
		assert(creates == (test == GOOD || test >= CREATE_FAIL));
		assert(tests == (test == GOOD || test >= TEST_FAIL));
		assert(sets == (test == GOOD || test >= SET_FAIL));
		assert(destroys == tests);
		if (!mode_ok)
			continue;
		int rc = atomic_update(DRM_FD, &f, 2.0);
		assert(rc == (ok ? 0 : test == EXPIRED || test == TIMEOUT ? 124 : 1));
		assert(flips == 1 && screen.commits == (test != UPDATE_FAIL));
		assert(closes == (test != UPDATE_FAIL && test != NO_FENCE));
		assert(polls == (test == INTERRUPTED ? 2 : closes && test != EXPIRED));
		assert(queries == (ok || test >= INFO_FAIL));
		assert(screen.sync_ok == (ok || test == CLOSE_FAIL));
		assert(screen.signaled_ns == (screen.sync_ok ? 1002345678 : 0));
	}
	printf("PASS: %d atomic KMS property, blob, commit and output fence cases\n", CASES);
	return 0;
}
