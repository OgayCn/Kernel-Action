// SPDX-License-Identifier: GPL-2.0-only
/* Fake only the device interfaces. Run kmstest.c with its own main(),
 * buffers, monotonic clocks, signal mask, waits, and both KMS paths.
 * Run only under native/test-private-client.py in the RAM-only guest.
 */
#undef NDEBUG
#include <assert.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <linux/sync_file.h>

static int trial_open(const char *, int);
static int trial_ioctl(int, unsigned long, void *);
static int trial_poll(struct pollfd *, nfds_t, int);
static ssize_t trial_read(int, void *, size_t);
static int trial_close(int);
static void *trial_map(void *, size_t, int, int, int, off_t);
static int wait_record(const sigset_t *, siginfo_t *, const struct timespec *);

#define HOUJI_KMS_ATOMIC 1
#define HOUJI_KMS_PRIVATE 1
#define open trial_open
#define ioctl trial_ioctl
#define poll trial_poll
#define read trial_read
#define close trial_close
#define mmap trial_map
#define sigtimedwait wait_record
#include "../diag/kmstest.c"
#undef sigtimedwait
#undef mmap
#undef close
#undef read
#undef poll
#undef ioctl
#undef open

enum { CARD = 80, HEAP, DMA0, DMA1, STD, REL, RET, CRTC = 37, PANEL = 52, PLANE = 41, MODE = 91, FB = 110 };
static unsigned tests, modesets, nalloc, nfb, writes, closed, verified;
static int dirty, active;
static unsigned standard, extra, signals, events, vblanks;
static uint64_t stamp;
static struct drm_event_vblank event;

static int wait_record(const sigset_t *set, siginfo_t *info, const struct timespec *limit)
{
	int sig = sigtimedwait(set, info, limit); /* real Linux signal, original mask */
	if (sig > 0) {
		assert(++signals <= 2 && !extra && events == signals * FLIPS && events == standard);
		assert(closed == standard && !active && !dirty);
		assert(sig == SIGUSR1 || sig == SIGUSR2);
		if (sig == SIGUSR2)
			assert(signals == 2 && getenv("ABORT_BASELINE") && access("/authorized", F_OK));
		if (signals == 2 && sig == SIGUSR1)
			assert(!getenv("ABORT_BASELINE") && !access("/authorized", F_OK));
		printf("E2E signal=%u USR%d events=%u extra=%u closes=%u\n",
		       signals, sig == SIGUSR1 ? 1 : 2, events, extra, closed);
		fflush(stdout);
	}
	return sig;
}

#define ROOT "/sys/kernel/debug/dri/0/"

/* Ordinary files in the guest rootfs. Use different base counts to catch
 * crossed IRQ or timeline fields. Write the same inodes at both endpoints.
 */
static void populate(void)
{
	unsigned val = standard + extra + 1;
	int pending = standard == 480 && getenv("ABORT_BASELINE") != NULL;
	FILE *f = fopen(ROOT "encoder45/cmd_progress", "w");
	assert(f);
	fprintf(f, "v=1 enc=45 connector=52 crtc=37 wr_idx=51 done_idx=30\n"
		"route_change=0 skip=0 reset=0 empty=0 fb=%u changed=%u\n"
		"start=%u auto=0 wr_cb=%u done_cb=%u idle=0\n"
		"wr_expired=0 done_expired=0 replay=0 wr_pending=%d done_pending=0 underrun=0\n",
		val, val - 1, val, val, val, pending);
	assert(!fclose(f));
	f = fopen(ROOT "debug/core_irq", "w");
	assert(f);
	fprintf(f, "idx:29 irq:1000 enable:1 cb:1\nidx:30 irq:%u enable:1 cb:1\n"
		"idx:51 irq:%u enable:1 cb:1\n", val + 11, val + 29);
	assert(!fclose(f));
	f = fopen(ROOT "crtc37/cmd_timelines", "w");
	assert(f);
	fprintf(f, "release_id=37 release_commit=%u release_done=%u release_error=0 release_reset=0\n"
		"retire_id=52 retire_commit=%u retire_done=%u retire_error=0 retire_reset=0\n",
		val + 3, val + 3, val + 5, val + 5);
	assert(!fclose(f));
}

static int trial_open(const char *p, int flags)
{
	assert(!access("/private-ci", F_OK) && access("/sys/devices", F_OK));
	if (!strcmp(p, "/dev/dri/card0")) {
		assert(flags == (O_RDWR | O_CLOEXEC));
		return CARD;
	}
	assert(!strcmp(p, "/dev/dma_heap/qcom,system"));
	return HEAP;
}

static void *trial_map(void *addr, size_t n, int prot, int flags, int fd, off_t off)
{
	assert(!addr && n == 12816384 && !off && (fd == DMA0 || fd == DMA1));
	assert(prot == (PROT_READ | PROT_WRITE) && flags == MAP_SHARED);
	return mmap(NULL, n, prot, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
}

static const char *const names[] = {
	"type", "CRTC_ID", "FB_ID", "SRC_X", "SRC_Y", "SRC_W", "SRC_H",
	"CRTC_X", "CRTC_Y", "CRTC_W", "CRTC_H", "MODE_ID", "ACTIVE",
	"output_fence", "output_fence_offset", "RETIRE_FENCE", "OUT_FENCE_PTR",
};

static int properties(struct drm_mode_obj_get_properties *p)
{
	uint32_t *ids = (void *)(uintptr_t)p->props_ptr;
	uint64_t *v = (void *)(uintptr_t)p->prop_values_ptr;
	assert(p->count_props >= 11);
	memset(v, 0, 11 * sizeof(*v));
	switch (p->obj_id) {
	case PANEL:
		assert(p->obj_type == DRM_MODE_OBJECT_CONNECTOR);
		ids[0] = 101;
		ids[1] = 115;
		v[0] = modesets ? CRTC : 0;
		v[1] = UINT64_MAX;
		p->count_props = 2;
		break;
	case CRTC:
		assert(p->obj_type == DRM_MODE_OBJECT_CRTC);
		ids[0] = 111;
		ids[1] = 112;
		ids[2] = 116;
		ids[3] = 113;
		ids[4] = 114;
		v[3] = UINT64_MAX;
		v[4] = 1;
		p->count_props = 5;
		break;
	case PLANE:
		assert(p->obj_type == DRM_MODE_OBJECT_PLANE && !modesets);
		for (int i = 0; i < 11; ++i)
			ids[i] = 100 + i;
		v[0] = 1;
		p->count_props = 11;
		break;
	default:
		abort();
	}
	return 0;
}

static int commit(struct drm_mode_atomic *a)
{
	uint32_t *obj = (void *)(uintptr_t)a->objs_ptr, *cnt = (void *)(uintptr_t)a->count_props_ptr;
	uint32_t *id = (void *)(uintptr_t)a->props_ptr;
	uint64_t *v = (void *)(uintptr_t)a->prop_values_ptr;
	assert(!active && !dirty && nfb == 2 && writes == 2 + standard + extra + modesets);
	if (a->flags & DRM_MODE_ATOMIC_ALLOW_MODESET) {
		assert(!modesets && !a->user_data && a->count_objs == 3);
		assert(obj[0] == PANEL && obj[1] == CRTC && obj[2] == PLANE);
		assert(cnt[0] == 1 && cnt[1] == 2 && cnt[2] == 10 && v[4] == FB);
		for (int i = 0; i < 13; ++i)
			assert(id[i] <= 112);
		if (a->flags & DRM_MODE_ATOMIC_TEST_ONLY) {
			assert(!tests);
			tests++;
			return 0;
		}
		assert(tests == 1 && a->flags == DRM_MODE_ATOMIC_ALLOW_MODESET);
		modesets++;
		return 0;
	}
	assert(modesets == 1 && v[0] == FB + ((standard + extra + 1) & 1));
	assert(verified == closed && closed == standard + extra * 2);
	if (a->flags & DRM_MODE_PAGE_FLIP_EVENT) {
		assert(a->flags == (DRM_MODE_PAGE_FLIP_EVENT | DRM_MODE_ATOMIC_NONBLOCK));
		assert(a->count_objs == 2 && obj[0] == PLANE && obj[1] == CRTC && cnt[0] == 1 && cnt[1] == 1);
		assert(id[0] == 102 && id[1] == 116 && a->user_data == standard + 1);
		assert(standard < 480 && standard == events && signals == standard / 240);
		int32_t *out = (void *)(uintptr_t)v[1];
		assert(*out == -1);
		*out = STD;
		active = 1;
		standard++;
	} else {
		assert(a->flags == DRM_MODE_ATOMIC_NONBLOCK && !a->user_data);
		assert(a->count_objs == 3 && obj[0] == PLANE && obj[1] == CRTC && obj[2] == PANEL);
		assert(cnt[0] == 1 && cnt[1] == 2 && cnt[2] == 1);
		assert(id[0] == 102 && id[1] == 114 && id[2] == 113 && id[3] == 115 && !v[1]);
		assert(standard == 480 && events == 480 && vblanks == 4 && extra < 240 && signals == 2);
		assert(!access("/authorized", F_OK));
		uint64_t *rel = (void *)(uintptr_t)v[2], *ret = (void *)(uintptr_t)v[3];
		assert(rel && ret && rel != ret && *rel == UINT64_MAX && *ret == UINT64_MAX);
		*rel = REL;
		*ret = RET;
		active = 6;
		extra++;
	}
	return 0;
}

static int trial_ioctl(int fd, unsigned long r, void *arg)
{
	if (r == DMA_HEAP_IOCTL_ALLOC) {
		struct dma_heap_allocation_data *a = arg;
		assert(fd == HEAP && nalloc < 2 && a->len == 12816384);
		a->fd = DMA0 + nalloc++;
		return 0;
	}
	if (r == DMA_BUF_IOCTL_SYNC) {
		struct dma_buf_sync *q = arg;
		assert(!active && (unsigned)fd == (writes < 2 ? DMA0 + writes : DMA0 + ((writes + 1) & 1)));
		assert(q->flags == (DMA_BUF_SYNC_WRITE | (dirty ? DMA_BUF_SYNC_END : DMA_BUF_SYNC_START)));
		if (dirty)
			++writes;
		dirty = !dirty;
		return 0;
	}
	if (r == SYNC_IOC_FILE_INFO) {
		struct sync_file_info *i = arg;
		struct sync_fence_info *c = (void *)(uintptr_t)i->sync_fence_info;
		assert(fd >= STD && fd <= RET && (active & (1 << (fd - STD))));
		assert(i->num_fences == 1 && c && stamp);
		i->status = 1;
		c->status = 1;
		c->timestamp_ns = stamp - (fd == RET ? 2000 : 0);
		verified++;
		return 0;
	}
	assert(fd == CARD);
	switch (r) {
	case DRM_IOCTL_VERSION:
		strcpy(((struct drm_version *)arg)->name, "msm_drm");
		break;
	case DRM_IOCTL_SET_CLIENT_CAP:
		assert(((struct drm_set_client_cap *)arg)->capability == DRM_CLIENT_CAP_ATOMIC);
		break;
	case DRM_IOCTL_MODE_GETRESOURCES: {
		struct drm_mode_card_res *p = arg;
		p->count_connectors = p->count_encoders = p->count_crtcs = 1;
		*(uint32_t *)(uintptr_t)p->connector_id_ptr = PANEL;
		*(uint32_t *)(uintptr_t)p->encoder_id_ptr = 45;
		*(uint32_t *)(uintptr_t)p->crtc_id_ptr = CRTC;
		break;
	}
	case DRM_IOCTL_MODE_GETCONNECTOR: {
		struct drm_mode_get_connector *p = arg;
		p->encoder_id = 45;
		p->count_modes = p->count_encoders = 1;
		p->connector_type = DRM_MODE_CONNECTOR_DSI;
		p->connection = 1;
		if (p->modes_ptr) {
			struct drm_mode_modeinfo *mode = (void *)(uintptr_t)p->modes_ptr;
			mode->hdisplay = 1200;
			mode->vdisplay = 2670;
			mode->vrefresh = 120;
			mode->type = DRM_MODE_TYPE_PREFERRED;
			strcpy(mode->name, "1200x2670x120cmd");
		}
		break;
	}
	case DRM_IOCTL_MODE_GETENCODER:
		((struct drm_mode_get_encoder *)arg)->possible_crtcs = 1;
		break;
	case DRM_IOCTL_PRIME_FD_TO_HANDLE: {
		struct drm_prime_handle *p = arg;
		p->handle = 20 + p->fd - DMA0;
		break;
	}
	case DRM_IOCTL_MODE_ADDFB2: {
		struct drm_mode_fb_cmd2 *p = arg;
		assert(p->handles[0] == 20 + nfb && nfb < 2 && p->pixel_format == DRM_FORMAT_XRGB8888);
		p->fb_id = FB + nfb++;
		break;
	}
	case DRM_IOCTL_MODE_GETPLANERESOURCES: {
		struct drm_mode_get_plane_res *p = arg;
		p->count_planes = 1;
		*(uint32_t *)(uintptr_t)p->plane_id_ptr = PLANE;
		break;
	}
	case DRM_IOCTL_MODE_GETPLANE: {
		struct drm_mode_get_plane *p = arg;
		p->possible_crtcs = p->count_format_types = 1;
		*(uint32_t *)(uintptr_t)p->format_type_ptr = DRM_FORMAT_XRGB8888;
		break;
	}
	case DRM_IOCTL_MODE_OBJ_GETPROPERTIES:
		return properties(arg);
	case DRM_IOCTL_MODE_GETPROPERTY: {
		struct drm_mode_get_property *p = arg;
		assert(p->prop_id >= 100 && p->prop_id <= 116);
		strcpy(p->name, names[p->prop_id - 100]);
		if (p->enum_blob_ptr) {
			struct drm_mode_property_enum *e = (void *)(uintptr_t)p->enum_blob_ptr;
			p->flags = DRM_MODE_PROP_ENUM;
			p->count_enum_blobs = 1;
			e->value = 1;
			strcpy(e->name, "Primary");
		}
		break;
	}
	case DRM_IOCTL_MODE_CREATEPROPBLOB:
		((struct drm_mode_create_blob *)arg)->blob_id = MODE;
		break;
	case DRM_IOCTL_MODE_DESTROYPROPBLOB:
		assert(modesets == 1);
		break;
	case DRM_IOCTL_MODE_ATOMIC:
		return commit(arg);
	case DRM_IOCTL_WAIT_VBLANK:
		assert(vblanks < 4 && extra == 0 && events == standard);
		vblanks++;
		((union drm_wait_vblank *)arg)->reply.sequence = standard + 100;
		break;
	default:
		abort();
	}
	return 0;
}

static int trial_poll(struct pollfd *q, nfds_t n, int ms)
{
	assert(ms > 0 && ms <= 2001);
	if (n == 1 && q[0].fd == CARD) {
		assert(!active && !extra && events + 1 == standard);
		q[0].revents = POLLIN;
		return 1;
	}
	assert((n == 1 && q[0].fd == STD && active == 1) ||
	       (n == 2 && q[0].fd == REL && q[1].fd == RET && active == 6));
	/* Let the real guest monotonic clock advance across each pass. */
	usleep(8400);
	stamp = (uint64_t)(now() * 1e9);
	event = (struct drm_event_vblank){
		.base = {.type = DRM_EVENT_FLIP_COMPLETE, .length = sizeof(event)},
		.user_data = standard, .crtc_id = CRTC, .sequence = standard + 100,
		.tv_sec = stamp / 1000000000, .tv_usec = stamp / 1000 % 1000000
	};
	for (unsigned i = 0; i < n; ++i)
		q[i].revents = POLLIN;
	return n;
}

static int trial_close(int fd)
{
	if (fd == HEAP)
		return 0;
	assert(fd >= STD && fd <= RET && (active & (1 << (fd - STD))));
	active &= ~(1 << (fd - STD));
	closed++;
	if (!active && extra == 240) {
		populate();
		assert(closed == 960 && closed == verified && writes == 722);
		printf("E2E final standard=%u events=%u extra=%u closes=%u vblanks=%u writes=%u\n",
		       standard, events, extra, closed, vblanks, writes);
		fflush(stdout);
	}
	return 0;
}

static ssize_t trial_read(int fd, void *out, size_t len)
{
	assert(fd == CARD && len >= sizeof(event) && !active && !extra && events + 1 == standard);
	events++;
	memcpy(out, &event, sizeof(event));
	if (events <= 4 || !(events % 60)) {
		FILE *f = fopen("/rd", "a");
		assert(f);
		fprintf(f, "HOUJI-RD: enc=45 n=%u base=%u wr=%u end=%u us=0 waits=0 max_us=0 timeouts=0\n",
		        events, events + 99, events + 100, events + 100);
		assert(!fclose(f));
	}
	if (events == 480)
		populate();
	return sizeof(event);
}
