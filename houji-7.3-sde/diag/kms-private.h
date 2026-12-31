/* SPDX-License-Identifier: GPL-2.0-only */
/* One N3 command-mode plane. Assumes a fresh DSI connector with its stock
 * zero retire offset, no other KMS writer, and one outstanding update.
 * Include after kms-atomic.h. Reuse its active plane without a modeset.
 */
#include <limits.h>
#include <linux/sync_file.h>

struct private_path {
	uint32_t connector, offset, release, retire;
	uint32_t commits, pairs;
	uint64_t last_ns[2];
};

/* This is a separate evidence check. A cached HW vsync timestamp may be
 * reused by a retire callback. It is not a negative sync_file status.
 */
enum { PRIVATE_TIME_UNCERTAIN = 3 };

static int private_prepare(struct private_path *p, int fd, uint32_t connector)
{
	struct property_ids crtc[] = { { "output_fence_offset" }, { "output_fence" } };
	struct property_ids conn = { .name = "RETIRE_FENCE" };

	*p = (struct private_path){ 0 };
	if (fd < 0 || !connector || !screen.fb || !screen.crtc || !screen.plane ||
	    read_props(fd, screen.crtc, DRM_MODE_OBJECT_CRTC, crtc, 2) ||
	    read_props(fd, connector, DRM_MODE_OBJECT_CONNECTOR, &conn, 1))
		return 1;
	p->connector = connector;
	p->offset = crtc[0].id;
	p->release = crtc[1].id;
	p->retire = conn.id;
	return 0;
}

/* Readiness does not imply success. Only query our own two sync files.
 * Do not log file names or fence details. Both waits share one deadline.
 */
static int private_wait_pair(const uint64_t slots[2], double deadline,
			     const uint64_t last[2], uint64_t stamps[2])
{
	struct pollfd q[2] = { { (int)slots[0], POLLIN, 0 }, { (int)slots[1], POLLIN, 0 } };

	while (q[0].fd >= 0 || q[1].fd >= 0) {
		double rem = (deadline - now()) * 1000.;
		if (rem <= 0)
			return 124;
		int ms = (int)rem;
		int rc = poll(q, 2, ms + (ms < rem));
		if (rc < 0 && errno == EINTR)
			continue;
		if (rc < 0)
			return 1;
		if (!rc || now() >= deadline)
			return 124;
		for (int i = 0; i < 2; i++) {
			if (!q[i].revents)
				continue;
			struct sync_fence_info child = { 0 };
			struct sync_file_info info = {
				.num_fences = 1, .sync_fence_info = (uintptr_t)&child,
			};
			if (q[i].fd < 0 || q[i].revents != POLLIN ||
			    ioctl(q[i].fd, SYNC_IOC_FILE_INFO, &info) ||
			    info.num_fences != 1 || info.status != 1 || child.status != 1 ||
			    !child.timestamp_ns)
				return 1;
			stamps[i] = child.timestamp_ns;
			q[i].fd = -1;
			if (now() >= deadline)
				return 124;
		}
	}
	return stamps[0] <= last[0] || stamps[1] <= last[1] ? PRIVATE_TIME_UNCERTAIN : 0;
}

/* No DRM event or standard KMS fence requested. SDE consumes the
 * current offset at property-set time. Set it first, on every commit.
 */
static int private_update(struct private_path *p, int fd, uint32_t fb)
{
	_Alignas(8) uint64_t slots[2] = { UINT64_MAX, UINT64_MAX };
	uint64_t stamps[2] = { 0 };
	uint32_t obj[] = { screen.plane, screen.crtc, p->connector }, count[] = { 1, 2, 1 };
	uint32_t prop[] = { screen.fb, p->offset, p->release, p->retire };
	uint64_t val[] = { fb, 0, (uintptr_t)&slots[0], (uintptr_t)&slots[1] };
	struct drm_mode_atomic a = {
		.flags = DRM_MODE_ATOMIC_NONBLOCK, .count_objs = 3,
		.objs_ptr = (uintptr_t)obj, .count_props_ptr = (uintptr_t)count,
		.props_ptr = (uintptr_t)prop, .prop_values_ptr = (uintptr_t)val,
	};
	int rc = 1;
	double deadline = now() + 2.0;

	/* The setters may already have installed one or both FDs on error.
	 * Never use the generic ioctl retry wrapper or close the card here.
	 */
	if (!p->connector || !fb || fd < 0)
		return 1;
	if (ioctl(fd, DRM_IOCTL_MODE_ATOMIC, &a))
		goto close_pair;
	p->commits++;
	if (slots[0] > INT_MAX || slots[1] > INT_MAX || slots[0] == slots[1] ||
	    slots[0] == (uint64_t)fd || slots[1] == (uint64_t)fd)
		goto close_pair;
	rc = private_wait_pair(slots, deadline, p->last_ns, stamps);

close_pair:
	for (int i = 0; i < 2; i++) {
		if (slots[i] > INT_MAX || slots[i] == (uint64_t)fd || (i && slots[1] == slots[0]))
			continue;
		if (close((int)slots[i]) && rc != 124)
			rc = 1;
	}
	if (!rc) {
		memcpy(p->last_ns, stamps, sizeof(stamps));
		p->pairs++;
	}
	return rc;
}
