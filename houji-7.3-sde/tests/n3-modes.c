// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t u32;
#define N3_PANEL_PA 3
#define DSI_OP_CMD_MODE 1
#define DSI_OP_VIDEO_MODE 2
#define DRM_DISPLAY_MODE_LEN 32
#define DRM_MODE_FLAG_PHSYNC 1
#define DRM_MODE_FLAG_PVSYNC 2
#define DRM_MODE_FLAG_DBLSCAN 4
#define DRM_MODE_FLAG_INTERLACE 8
#define check_mul_overflow(a,b,r) __builtin_mul_overflow(a,b,r)
#define DIV_ROUND_CLOSEST_ULL(n,d) (((n)+(d)/2)/(d))
#define mul_u32_u32(a,b) ((uint64_t)(a)*(b))
#define mi_get_panel_id_by_dsi_panel(p) ((p)->id)
#define SDE_KMS_INFO_MAX_SIZE 4096
#define WARN_ON(x) assert(!(x))
#define IS_ERR(x) ((x)==&err_blob)
#define PTR_ERR(x) (-ENOMEM)
#define vfree free
#define vzalloc(n) (fail_alloc ? NULL : calloc(1,n))
#define list_for_each_entry(pos,h,member) for ((pos)=*(h); (pos); (pos)=(pos)->next)

struct dsi_panel { int id; };
struct dsi_display_mode {
    struct {
        u32 h_active,v_active,h_front_porch,h_back_porch,h_sync_width,h_skew;
        u32 v_front_porch,v_back_porch,v_sync_width,refresh_rate,h_sync_polarity,v_sync_polarity;
    } timing;
    u32 panel_mode_caps;
};
struct drm_display_mode {
    int clock, flags, hdisplay, vdisplay, hsync_start, hsync_end, htotal, hskew;
    int vsync_start, vsync_end, vtotal, vscan;
    char name[DRM_DISPLAY_MODE_LEN];
    struct drm_display_mode *next;
};
struct sde_kms_info { char data[SDE_KMS_INFO_MAX_SIZE]; u32 len; };
struct drm_mode_object { int id; };
struct drm_property { int id; };
struct drm_device { int generation; };
struct drm_connector {
    struct drm_display_mode *modes;
    struct drm_device *dev;
    struct drm_mode_object base;
};
struct drm_property_blob { struct drm_mode_object base; size_t size; char data[4096]; };
struct sde_connector {
    struct drm_connector base;
    struct drm_property *n3_mode_prop;
    struct drm_property_blob *n3_mode_blob;
};
static struct drm_property_blob err_blob;
static int fail_alloc, fail_create, fail_set, live;
static struct drm_property_blob *drm_property_create_blob(struct drm_device *dev,
                                                           size_t length, const void *data)
{
    if (fail_create) return &err_blob;
    struct drm_property_blob *b = malloc(sizeof(*b));
    assert(b && length && length<=sizeof(b->data));
    b->base.id=++dev->generation;
    b->size=length;
    memcpy(b->data,data,length);
    ++live;
    return b;
}
static void drm_property_blob_put(struct drm_property_blob *b)
{
    if (b) { assert(live>0 && b!=&err_blob); --live; free(b); }
}
static int drm_object_property_set_value(struct drm_mode_object *o, struct drm_property *p, int id)
{
    assert(o && p);
    if (fail_set && id) return -EINVAL;
    o->id=id;
    return 0;
}

/* In the kernel int64_t is s64 even on LP64 hosts. */
#define int64_t long long
#include "modes.inc"
#undef int64_t
static struct dsi_display_mode source[] = {
#include "rows.inc"
};
static const struct mi_n3_mode expect[] = {
    {120,0,120,120,"normal"},{60,0,60,60,"normal"},{40,0,40,40,"normal"},
    {30,0,30,30,"normal"},{24,0,24,24,"normal"},{120,1,120,10,"idle"},
    {120,1,120,1,"idle"},{90,0,90,90,"normal"},{120,2,120,10,"auto"},
    {120,3,60,24,"qsync"},{120,5,120,127,"test"}
};
static void refresh(struct sde_connector *s, struct drm_display_mode *m, int mask)
{
    struct drm_display_mode **next = &s->base.modes;
    char text[4096] = {0};
    int used=0;
    for (int i=10;i>=0;i--) if (mask & (1<<i)) {
        *next = &m[i];
        next = &m[i].next;
        const struct mi_n3_mode *v = expect+i;
        int n = snprintf(text+used,sizeof(text)-used,
            "mode_name=%s\ntiming_refresh_rate=%u\nddic_mode=%u\n"
            "sf_refresh_rate=%u\nddic_min_refresh_rate=%u\n",
            m[i].name,v->timing,v->kind,v->sf,v->minimum);
        assert(n>0 && n<(int)sizeof(text)-used);
        used+=n;
    }
    *next=NULL;
    assert(mi_n3_publish_modes(s,true)==0);
    assert(live==!!mask && !!s->n3_mode_blob==!!mask);
    assert(s->base.base.id==(mask?s->n3_mode_blob->base.id:0));
    if (mask) {
        assert(s->n3_mode_blob->size==used+1);
        assert(!memcmp(text,s->n3_mode_blob->data,used+1));
    }
}

int main(void)
{
    struct drm_display_mode m[11], before[11];
    struct dsi_panel panel={N3_PANEL_PA}, other={0};
    int pairs=0;
    for (int i=0;i<11;i++) {
        char name[64];
        const struct mi_n3_mode *v=expect+i;
        dsi_convert_to_drm_mode(source+i,&m[i]);
        before[i]=m[i];
        mi_n3_name_mode(&other,m+i);
        assert(!memcmp(&before[i],&m[i],sizeof(m[i])));
        mi_n3_name_mode(&panel,m+i);
        mi_n3_name_mode(&panel,m+i);
        assert(drm_mode_match_timings(&before[i],&m[i]) && m[i].clock==before[i].clock);
        struct dsi_display_mode back;
        convert_to_dsi_mode(m+i,&back);
        for (int j=0;j<11;j++)
            assert(dsi_display_match_timings(&back,source+j,DSI_MODE_MATCH_FULL_TIMINGS)==(j==i));
        snprintf(name,sizeof(name),"1200x2670x%ucmd",v->timing);
        if (v->kind) snprintf(name+strlen(name),sizeof(name)-strlen(name),"@%ux%u%s",
                              v->sf,v->minimum,v->label);
        assert(!strcmp(name,m[i].name));
        for (int j=0;j<i;j++) {
            if (!strcmp(before[i].name,before[j].name)) ++pairs;
            assert(strcmp(m[i].name,m[j].name));
            assert(!drm_mode_match_timings(m+i,m+j) || m[i].clock!=m[j].clock);
        }
    }
    assert(pairs==15);
    struct drm_display_mode copy=m[0];
    struct mi_n3_mode decoded;
    int valid=0;
    for (int i=0;i<65536;i++) {
        copy.hskew=i;
        valid+=mi_n3_decode(&copy,&decoded);
    }
    assert(valid==6);
    copy=m[9];
    copy.clock=0;
    assert(!mi_n3_decode(&copy,&decoded));
    copy=m[9];
    copy.hdisplay++;
    assert(!mi_n3_decode(&copy,&decoded));
    struct drm_property prop={1};
    struct drm_device dev={0};
    struct sde_connector s={.base.dev=&dev};
    assert(!mi_n3_publish_modes(&s,true) && !live);
    s.n3_mode_prop=&prop;
    for (int i=0;i<2048;i++) refresh(&s,m,i);
    for (int i=0;i<6;i++) {
        refresh(&s,m,2047);
        copy=m[0];
        if (i==0) fail_alloc=1;
        if (i==1) fail_create=1;
        if (i==2) fail_set=1;
        if (i==3) m[0].hskew=1;
        if (i==4) m[0].name[0]='?';
        if (i==5) m[0]=before[1];
        assert(mi_n3_publish_modes(&s,true)==(i<2?-ENOMEM:-EINVAL));
        assert(!live && !s.n3_mode_blob && !s.base.base.id);
        m[0]=copy;
        fail_alloc=fail_create=fail_set=0;
    }
    refresh(&s,m,2047);
    assert(!mi_n3_publish_modes(&s,false) && !live);
    printf("PASS N3 mode table: 15 duplicate pairs -> 0, 121 timing comparisons, "
           "65536 skews, 2048 subsets, 6 errors\n");
    return 0;
}
