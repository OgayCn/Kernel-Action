// SPDX-License-Identifier: GPL-2.0-only
/* Deliberately omits all client/event objects. This is not a kernel build. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
typedef uint32_t u32;
typedef int atomic_t;
#define atomic_inc(p) ((void)++*(p))
#define atomic_read(p) (*(p))
#define atomic_add_unless(p,a,n) (*(p) == (n) ? false : (*(p) += (a), true))
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,y) ((x)=(y))
#include "stats.h"
struct object { u32 id; };
struct drm_encoder { struct object base; bool primary, dsi, clone; int intf; };
struct drm_plane_state { void *crtc, *fb; u32 src_w, src_h, crtc_w, crtc_h; };
struct drm_plane { struct drm_plane_state *state, *prev; struct drm_plane *next; };
struct drm_crtc_state {
	bool active, enable;
	u32 encoder_mask;
	void *state;
	struct { int hdisplay, vdisplay, clock; } mode;
};
struct sde_fence_context { u32 drm_id, done_count, signal_error_count, reset_count; };
struct drm_crtc { struct object base; struct drm_crtc_state *state; struct drm_plane *planes;
	struct sde_fence_context *output_fence; };
struct binding { struct drm_crtc *crtc; struct drm_encoder *best_encoder; };
struct drm_connector { struct object base; int connector_type; struct binding *state;
	struct sde_fence_context *retire_fence; };
#define to_sde_crtc(c) (c)
#define to_sde_connector(c) (c)
#define IS_ERR_OR_NULL(p) (!(p) || (uintptr_t)(p) >= (uintptr_t)-4095)
static bool houji_native_report;
static int reports;
static char message[256];
#define KERN_NOTICE ""
#define printk_deferred(...) do { ++reports; snprintf(message, sizeof(message), __VA_ARGS__); } while (0)
struct sde_crtc_state {
	struct drm_crtc_state base;
	unsigned num_connectors;
	struct drm_connector *connectors[2];
};
struct sde_encoder_virt {
	struct drm_encoder base;
	struct sde_cmd_progress progress;
	struct sde_encoder_phys *phys_cmd_encs[1];
};
struct seq_file { void *private; char buf[600]; };
#define seq_printf(s,...) snprintf((s)->buf+strlen((s)->buf),sizeof((s)->buf)-strlen((s)->buf),__VA_ARGS__)
#define to_sde_encoder_virt(x) ((struct sde_encoder_virt *)(x))
#define to_sde_crtc_state(x) ((struct sde_crtc_state *)(x))
#define DRM_MODE_CONNECTOR_DSI 16
#define INTF_MODE_CMD 3
#define sde_encoder_is_primary_display(e) ((e)->primary)
#define sde_encoder_is_dsi_display(e) ((e)->dsi)
#define sde_encoder_get_intf_mode(e) ((e)->intf)
#define sde_encoder_in_clone_mode(e) ((e)->clone)
#define drm_encoder_mask(e) 8u
#define drm_atomic_crtc_for_each_plane(p,c) for((p)=(c)->planes;(p);(p)=(p)->next)
#define drm_atomic_get_old_plane_state(s,p) ((p)->prev)

enum sde_intr_idx { INTR_IDX_CTL_DONE, INTR_IDX_WRPTR, INTR_IDX_MAX };
enum frame_trigger_mode_type { FRAME_DONE_WAIT_POSTED_START };
struct sde_encoder_irq {
	int irq_idx;
	struct { void (*func)(void *, int); } cb;
};
struct sde_hw_ctl { struct {
	int (*trigger_start)(struct sde_hw_ctl *);
	int (*get_scheduler_status)(struct sde_hw_ctl *);
	void (*trigger_output_fence_override)(struct sde_hw_ctl *);
} ops; };
struct sde_encoder_wait_info { int timeout_ms; };
struct sde_encoder_phys {
	struct drm_encoder *parent;
	struct sde_encoder_irq irq[2];
	struct sde_hw_ctl *hw_ctl;
	int intf_mode, enable_state, pending_retire_fence_cnt, pending_kickoff_cnt, underrun_cnt;
	int hw_pp, recovered, autorefresh_disable_trans;
	enum frame_trigger_mode_type frame_trigger_mode;
	struct { void (*handle_frame_done)(struct drm_encoder *, struct sde_encoder_phys *, int); } parent_ops;
	struct { struct { int hw_fence_rev; } *catalog; } *sde_kms;
};
struct sde_encoder_phys_cmd {
	struct sde_encoder_phys base;
	int frame_tx_timeout_report_cnt, wr_ptr_wait_success;
	struct { int kickoff_cnt; } autorefresh;
};
struct sde_hw_pp_vsync_info { int pp_idx; };
static int wait_ret, latched, start_ret, writes, auto_frames, events;
static int trigger(struct sde_hw_ctl *ctl) { ++writes; return start_ret; }
static int idle(struct sde_hw_ctl *ctl) { return 1; }
static void frame(struct drm_encoder *enc, struct sde_encoder_phys *p, int type) { ++events; }
#define to_sde_encoder_phys_cmd(p) ((struct sde_encoder_phys_cmd *)(p))
#define sde_encoder_phys_cmd_is_master(p) true
#define _sde_encoder_wait_timeout(...) wait_ret
#define sde_core_irq_read(...) latched
#define _sde_encoder_phys_cmd_get_autorefresh_property(...) auto_frames
#define _sde_encoder_phys_cmd_config_autorefresh(...) ((void)0)
#define sde_cmd_flip_arm(...) ((void)0)
#define sde_encoder_helper_get_pp_line_count(p,i) ((void)(i))
#define sde_connector_get_qsync_mode(...) 0
#define sde_encoder_override_tearcheck_rd_ptr(...) ((void)0)
#define spin_lock(...) ((void)0)
#define spin_unlock(...) ((void)0)
#define spin_lock_irqsave(p,f) ((f)=1)
#define spin_unlock_irqrestore(p,f) ((void)(f))
#define local_irq_save(f) ((f)=1)
#define local_irq_restore(f) ((void)(f))
#define wake_up_all(...) ((void)0)
#define BIT(n) (1u << (n))
#define test_bit(...) true
#define SDE_ERROR(...) ((void)0)
#define SDE_ERROR_PHYS(...) ((void)0)
#define SDE_DEBUG_PHYS(...) ((void)0)
#define SDE_EVT32(...) ((void)0)
#define SDE_EVT32_VERBOSE(...) ((void)0)
#define SDE_EVT32_IRQ(a,b,c,d,e,...) do { (void)ctl; (void)(e); } while (0)
#define SDE_ATRACE_BEGIN(...) ((void)0)
#define SDE_ATRACE_END(...) ((void)0)
#define SDE_ENC_DISABLED 0
#define MAX_CHANNELS_PER_ENC 2
#define INVALID_CTL_STATUS 0
#define EVT_TIME_OUT_SPLIT 2
#define SDE_ENCODER_FRAME_EVENT_DONE 1
#define SDE_ENCODER_FRAME_EVENT_SIGNAL_RELEASE_FENCE 2
#define SDE_ENCODER_FRAME_EVENT_SIGNAL_RETIRE_FENCE 4
#include "replay.inc"
int main(void)
{
	int buf[2];
	struct sde_encoder_virt v = { .base = {{45}, true, true, false, INTF_MODE_CMD} };
	struct sde_cmd_progress *p = &v.progress;
	struct drm_crtc_state old = { .state = buf };
	struct sde_crtc_state s = { .base = {true, true, 8, NULL, {1200,2670,150000}}, .num_connectors=1 };
	struct drm_crtc crtc = { {36}, &s.base, NULL, NULL };
	struct binding link = { &crtc, &v.base };
	struct drm_connector conn = { {52}, DRM_MODE_CONNECTOR_DSI, &link, NULL };
	struct drm_plane_state a = { &crtc, &buf[0], 8,8,8,8 }, b = a;
	struct drm_plane plane = { &a, &b, NULL };
	struct sde_hw_ctl ctl = { .ops={trigger, idle, NULL} };
	struct sde_encoder_phys_cmd cmd = { .base = {
		.parent=&v.base, .hw_ctl=&ctl, .hw_pp=1, .intf_mode=INTF_MODE_CMD, .enable_state=1,
		.irq={{30,{sde_encoder_phys_cmd_ctl_done_irq}}, {48,{sde_encoder_phys_cmd_wr_ptr_irq}}},
		.parent_ops={frame} } };
	struct sde_encoder_phys *phys=&cmd.base;
	struct sde_encoder_wait_info wait={84};
	struct seq_file file = { .private=&v };
	v.phys_cmd_encs[0]=phys;
	s.connectors[0]=&conn;
#define NOTE() sde_cmd_note_commit(&v.base, &crtc, &old, false)
	v.base.primary=false; NOTE(); v.base.primary=true;
	v.base.dsi=false; NOTE(); v.base.dsi=true;
	assert(!p->skip && !p->connector && !p->empty);
	s.base.active=false; NOTE(); s.base.active=true;
	s.base.mode.clock=0; NOTE(); s.base.mode.clock=150000;
	s.base.mode.hdisplay=1080; NOTE(); s.base.mode.hdisplay=1200;
	v.base.clone=true; NOTE(); v.base.clone=false;
	s.num_connectors=2; NOTE(); s.num_connectors=1;
	link.best_encoder=NULL; NOTE(); link.best_encoder=&v.base;
	old.state=NULL; NOTE(); old.state=buf;
	assert(p->skip==7 && !p->fb && !p->empty);
	NOTE(); crtc.planes=&plane;
	a.fb=NULL; NOTE(); a.fb=&buf[0];
	a.src_h=0; NOTE(); a.src_h=8;
	sde_cmd_note_commit(&v.base,&crtc,&old,true);
	assert(p->empty==3 && !p->fb && p->reset==1);
	plane.prev=NULL; NOTE(); plane.prev=&b; NOTE();
	assert(p->fb==2 && !p->changed);
	a.fb=&buf[1]; NOTE(); assert(p->fb==3 && p->changed==1);
	crtc.base.id++; NOTE(); assert(p->route_change==1 && p->crtc==37 && p->connector==52);
	for (int i=0; i<480; ++i) {
		b.fb=a.fb; a.fb=&buf[i%2];
		NOTE();
		phys->pending_kickoff_cnt=phys->pending_retire_fence_cnt=1;
		sde_encoder_phys_cmd_trigger_start(phys);
		if (i%2) sde_encoder_phys_cmd_ctl_done_irq(phys,30);
		sde_encoder_phys_cmd_wr_ptr_irq(phys,48);
		if (!(i%2)) sde_encoder_phys_cmd_ctl_done_irq(phys,30);
	}
	assert(p->fb==484 && p->changed==482 && !p->wr_expired && !p->done_expired);
	assert(writes==480 && p->start==480 && p->wr==480 && p->done==480 && events==960);
	sde_encoder_phys_cmd_wr_ptr_irq(phys,48); sde_encoder_phys_cmd_ctl_done_irq(phys,30);
	assert(p->wr==480 && p->done==480 && events==960);
	auto_frames=1; sde_encoder_phys_cmd_trigger_start(phys); auto_frames=0;
	assert(p->autorefresh==1 && p->start==480 && writes==480);
	start_ret=-EINVAL; sde_encoder_phys_cmd_trigger_start(phys); start_ret=0;
	assert(p->start==480 && writes==481);
	phys->pending_kickoff_cnt=1; cmd.wr_ptr_wait_success=true;
	assert(_sde_encoder_phys_cmd_is_scheduler_idle(phys));
	assert(p->idle==1 && p->done==480 && !phys->pending_kickoff_cnt);
	phys->pending_kickoff_cnt=1;
	assert(sde_encoder_helper_wait_for_irq(phys,INTR_IDX_CTL_DONE,&wait)==-ETIMEDOUT);
	assert(p->done_expired==1 && !p->replay && p->done==480 && phys->pending_kickoff_cnt==1);
	latched=1; assert(!sde_encoder_helper_wait_for_irq(phys,INTR_IDX_CTL_DONE,&wait));
	assert(p->done_expired==2 && p->replay==1 && p->done==481 && !phys->pending_kickoff_cnt);
	phys->pending_retire_fence_cnt=1;
	assert(!sde_encoder_helper_wait_for_irq(phys,INTR_IDX_WRPTR,&wait));
	assert(p->wr_expired==1 && p->replay==2 && p->wr==481);
	wait_ret=1; assert(!sde_encoder_helper_wait_for_irq(phys,INTR_IDX_WRPTR,&wait));
	assert(p->wr_expired==1 && p->replay==2);
	phys->irq[INTR_IDX_WRPTR].irq_idx=-EINVAL;
	assert(!sde_encoder_helper_wait_for_irq(phys,INTR_IDX_WRPTR,&wait));
	assert(p->wr_expired==1 && p->wr==481);
	phys->irq[INTR_IDX_WRPTR].irq_idx=51;
	sde_encoder_phys_cmd_trigger_start(phys);
	assert(p->route_change==2 && p->start==481);
	assert(!sde_cmd_progress_show(&file,NULL));
	assert(strstr(file.buf,"enc=45 connector=52 crtc=37 wr_idx=51 done_idx=30"));
	assert(strstr(file.buf,"wr_expired=1 done_expired=2 replay=2"));
	assert(!reports);
	struct sde_fence_context release = {37, 30, 0, 0}, retire = {52, 28, 0, 0};
	crtc.output_fence = &release;
	conn.retire_fence = &retire;
	houji_native_report = true;
	memset(p, 0, sizeof(*p));
	for (int i=1; i<=32768; ++i) {
		int before = reports;
		NOTE();
		assert(reports == before + (i==1 || i==32 || i==256 ||
					   i==1024 || i==4096 || i==16384));
	}
	assert(reports==6 && strstr(message, "fb=16384 ") &&
	       strstr(message, "valid=1 release=30 retire=28 flags=0\n"));
	p->fb=31; p->start=29; p->wr=28; p->done=27;
	p->wr_expired=p->replay=p->route_change=1;
	retire.signal_error_count=release.reset_count=1;
	NOTE();
	assert(strstr(message, "start=29 wr=28 done=27 valid=1 release=30 retire=28 flags=31\n"));
	p->fb=31; release.drm_id++; NOTE();
	assert(strstr(message, "valid=0 release=0 retire=0 flags=28\n"));
	p->fb=31; crtc.output_fence = NULL; NOTE();
	assert(strstr(message, "valid=0 release=0 retire=0 flags=28\n"));
	p->fb=31; crtc.output_fence = &release; release.drm_id--;
	conn.retire_fence = (void *)(uintptr_t)-22; NOTE();
	assert(strstr(message, "valid=0 release=0 retire=0 flags=28\n"));
	assert(reports==10);
	printf("%sPASS synthetic no-event progress replay\n",file.buf);
}
