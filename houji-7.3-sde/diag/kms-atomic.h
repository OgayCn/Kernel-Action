/* SPDX-License-Identifier: GPL-2.0-only */
/* An isolated single-connector, single-CRTC, single-primary-plane probe.
 * Use the standard KMS OUT_FENCE_PTR, not a vendor-private fence property.
 */
#include <linux/sync_file.h>
struct atomic_display {
	uint32_t crtc, plane, out_fence, fb;
	uint32_t commits, sync_ok;
	uint64_t signaled_ns;
};

static struct atomic_display screen;

struct property_ids {
	const char *name;
	uint32_t id;
	uint64_t value;
};

static int read_props(int fd, uint32_t object, uint32_t type,
		      struct property_ids *wanted, unsigned int n)
{
	uint32_t ids[512];
	uint64_t values[512];
	struct drm_mode_obj_get_properties p = {
		.obj_id = object, .obj_type = type, .count_props = 512,
		.props_ptr = (uintptr_t)ids, .prop_values_ptr = (uintptr_t)values,
	};
	if (ioctl(fd, DRM_IOCTL_MODE_OBJ_GETPROPERTIES, &p) || !p.count_props || p.count_props > 512) {
		say("ATOMIC object %u read properties FAILED", object);
		return -1;
	}
	for (unsigned int j = 0; j < p.count_props; ++j) {
		struct drm_mode_get_property q = { .prop_id = ids[j] };

		if (!ids[j] || ioctl(fd, DRM_IOCTL_MODE_GETPROPERTY, &q))
			return -1;
		for (unsigned int k = 0; k < n; ++k) {
			if (strncmp(q.name, wanted[k].name, sizeof(q.name)))
				continue;
			if (wanted[k].id)
				return -1;
			wanted[k].id = ids[j];
			wanted[k].value = values[j];
		}
	}
	for (unsigned int k = 0; k < n; ++k) {
		if (!wanted[k].id) {
			say("ATOMIC missing %s on %u FAILED", wanted[k].name, object);
			return -1;
		}
	}
	return 0;
}

static int is_primary(int fd, const struct property_ids *p)
{
	struct drm_mode_property_enum types[16];
	struct drm_mode_get_property q = {
		.prop_id = p->id, .enum_blob_ptr = (uintptr_t)types, .count_enum_blobs = 16,
	};
	if (ioctl(fd, DRM_IOCTL_MODE_GETPROPERTY, &q) || !(q.flags & DRM_MODE_PROP_ENUM) ||
	    !q.count_enum_blobs || q.count_enum_blobs > 16)
		return -1;
	for (unsigned int j = 0; j < q.count_enum_blobs; ++j)
		if (types[j].value == p->value)
			return !strncmp(types[j].name, "Primary", sizeof(types[j].name));
	return -1;
}

static int choose_primary(int fd, uint32_t index)
{
	uint32_t ids[128];
	struct drm_mode_get_plane_res r = { .plane_id_ptr = (uintptr_t)ids, .count_planes = 128 };

	if (index >= 32 || ioctl(fd, DRM_IOCTL_MODE_GETPLANERESOURCES, &r) ||
	    !r.count_planes || r.count_planes > 128)
		return -1;
	for (unsigned int j = 0; j < r.count_planes; j++) {
		struct property_ids type = { .name = "type" };
		uint32_t formats[512];
		struct drm_mode_get_plane p = {
			.plane_id = ids[j], .format_type_ptr = (uintptr_t)formats, .count_format_types = 512,
		};
		if (ioctl(fd, DRM_IOCTL_MODE_GETPLANE, &p) || p.count_format_types > 512)
			return -1;
		if (!(p.possible_crtcs & (1u << index)) || (p.crtc_id && p.crtc_id != screen.crtc))
			continue;
		if (read_props(fd, ids[j], DRM_MODE_OBJECT_PLANE, &type, 1))
			return -1;
		int primary = is_primary(fd, &type);
		if (primary < 0)
			return -1;
		if (!primary)
			continue;
		for (unsigned int m = 0; m < p.count_format_types; ++m)
			if (formats[m] == DRM_FORMAT_XRGB8888) {
				screen.plane = ids[j];
				return 0;
			}
	}
	return -1;
}

static int atomic_mode(int fd, uint32_t index, uint32_t connector, const struct drm_mode_crtc *s)
{
	struct property_ids conn = { .name = "CRTC_ID" };
	struct property_ids crtc[] = { { "MODE_ID" }, { "ACTIVE" }, { "OUT_FENCE_PTR" } };
	struct property_ids plane[] = {
		{ "CRTC_ID" }, { "FB_ID" }, { "SRC_X" }, { "SRC_Y" }, { "SRC_W" }, { "SRC_H" },
		{ "CRTC_X" }, { "CRTC_Y" }, { "CRTC_W" }, { "CRTC_H" },
	};
	struct drm_mode_create_blob blob = { .data = (uintptr_t)&s->mode, .length = sizeof(s->mode) };
	uint64_t w = s->mode.hdisplay, h = s->mode.vdisplay;

	screen.crtc = s->crtc_id;
	if (w != 1200 || h != 2670 || choose_primary(fd, index) ||
	    read_props(fd, connector, DRM_MODE_OBJECT_CONNECTOR, &conn, 1) ||
	    (conn.value && conn.value != screen.crtc) ||
	    read_props(fd, screen.crtc, DRM_MODE_OBJECT_CRTC, crtc, 3) ||
	    read_props(fd, screen.plane, DRM_MODE_OBJECT_PLANE, plane, 10)) {
		say("ATOMIC single-plane setup FAILED");
		return 1;
	}
	screen.fb = plane[1].id;
	screen.out_fence = crtc[2].id;
	if (ioctl(fd, DRM_IOCTL_MODE_CREATEPROPBLOB, &blob) || !blob.blob_id) {
		say("ATOMIC mode blob FAILED");
		return 1;
	}
	uint32_t objects[] = { connector, screen.crtc, screen.plane }, counts[] = { 1, 2, 10 };
	uint32_t props[13] = { conn.id, crtc[0].id, crtc[1].id };
	uint64_t values[13] = {
		screen.crtc, blob.blob_id, 1, screen.crtc, s->fb_id, 0, 0, w << 16, h << 16, 0, 0, w, h,
	};
	for (int j = 0; j < 10; ++j)
		props[j + 3] = plane[j].id;
	struct drm_mode_atomic a = {
		.flags = DRM_MODE_ATOMIC_ALLOW_MODESET | DRM_MODE_ATOMIC_TEST_ONLY,
		.count_objs = 3, .objs_ptr = (uintptr_t)objects, .count_props_ptr = (uintptr_t)counts,
		.props_ptr = (uintptr_t)props, .prop_values_ptr = (uintptr_t)values,
	};
	struct drm_mode_destroy_blob d = { .blob_id = blob.blob_id };
	int rc = ioctl(fd, DRM_IOCTL_MODE_ATOMIC, &a);

	if (rc) {
		say("ATOMIC TEST_ONLY FAILED: %s", strerror(errno));
	} else {
		say("ATOMIC TEST_ONLY ok primary XR24 full frame");
		a.flags = DRM_MODE_ATOMIC_ALLOW_MODESET;
		rc = ioctl(fd, DRM_IOCTL_MODE_ATOMIC, &a);
		if (rc)
			say("ATOMIC blocking modeset FAILED: %s", strerror(errno));
	}
	if (ioctl(fd, DRM_IOCTL_MODE_DESTROYPROPBLOB, &d)) {
		say("ATOMIC release mode blob FAILED");
		return 1;
	}
	if (rc)
		return 1;
	say("ATOMIC modeset complete, nonblocking flips with OUT_FENCE_PTR");
	return 0;
}

/* Wait for the sync_file on the same deadline as the matching flip event.
 * If the event is signalled first, the DRM fd retains it for the next read.
 */
static int atomic_update(int fd, const struct drm_mode_crtc_page_flip *f, double deadline)
{
	int32_t out = -1;
	uint32_t objects[] = { screen.plane, screen.crtc }, counts[] = { 1, 1 };
	uint32_t props[] = { screen.fb, screen.out_fence };
	uint64_t values[] = { f->fb_id, (uintptr_t)&out };
	struct drm_mode_atomic a = {
		.flags = DRM_MODE_ATOMIC_NONBLOCK | DRM_MODE_PAGE_FLIP_EVENT,
		.count_objs = 2, .objs_ptr = (uintptr_t)objects, .count_props_ptr = (uintptr_t)counts,
		.props_ptr = (uintptr_t)props, .prop_values_ptr = (uintptr_t)values, .user_data = f->user_data,
	};
	if (ioctl(fd, DRM_IOCTL_MODE_ATOMIC, &a)) {
		say("ATOMIC commit FAILED: %s", strerror(errno));
		return 1;
	}
	screen.commits++;
	if (out < 0) {
		say("ATOMIC missing output fence FAILED");
		return 1;
	}
	struct pollfd p = { .fd = out, .events = POLLIN };
	struct sync_fence_info child = { 0 };
	struct sync_file_info info = {
		.num_fences = 1, .sync_fence_info = (uintptr_t)&child,
	};
	int rc;
	do {
		int left = (deadline - now()) * 1000;
		rc = left > 0 ? poll(&p, 1, left) : 0;
	} while (rc < 0 && errno == EINTR);
	if (!rc) {
		say("ATOMIC fence TIMEOUT");
		rc = 124;
	} else if (rc < 0 || p.revents != POLLIN || ioctl(out, SYNC_IOC_FILE_INFO, &info) ||
		   info.num_fences != 1 || info.status != 1 || child.status != 1 || !child.timestamp_ns) {
		say("ATOMIC fence status %d FAILED", info.status);
		rc = 1;
	} else {
		screen.sync_ok++;
		screen.signaled_ns = child.timestamp_ns;
		rc = 0;
	}
	if (close(out)) {
		say("ATOMIC close fence FAILED");
		return 1;
	}
	return rc;
}
