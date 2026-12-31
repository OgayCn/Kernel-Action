// SPDX-License-Identifier: GPL-2.0-only
/* Host-only mocks. The tested code in driver.inc comes from the patched source. */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <stddef.h>
#include <sys/types.h>

typedef uint64_t u64;
typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
typedef int64_t ktime_t;
#define BIT(i) (1U << (i))
#define BIT_ULL(i) (1ULL << (i))
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "%s:%d failed: %s\n", \
        __FILE__, __LINE__, #x); exit(1); } } while (0)
#define SZ_4K 4096u
#define PAGE_SHIFT 12
#define ENOTSUPP 524
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define ERR_CAST(p) ((void *)(p))
#define PTR_ERR(p) ((intptr_t)(p))
#define GFP_KERNEL 0
#define kzalloc(n, flag) calloc(1, (n))
#define kfree(p) free((void *)(p))
static unsigned int fail_at, allocations;
#define devm_kzalloc(dev, n, flag) (++allocations == fail_at ? NULL : kzalloc(n, flag))
#define devm_kfree(dev, p) kfree(p)
#define DISP_DEV_ERR(...) ((void)0)
#define DRM_ERROR(...) ((void)0)
#define DSI_CTRL_ERR(...) ((void)0)
#define DSI_CTRL_DEBUG(...) ((void)0)
#define SDE_EVT32(...) ((void)0)
#define pr_info(...) ((void)0)
#define houji_dsi_snapshot(ctrl, stage) ((void)0)
#include "types.inc"

enum { DMA_BIDIRECTIONAL, MSM_BO_WC = 0x20000, MSM_BO_UNCACHED = 0x40000 };
struct page { int unused; };
struct device { int unused; };
#define READ_ONCE(x) (x)
struct msm_drm_private { struct { bool houji_retention; int houji_bus_error; } phandle; };
struct drm_device { struct device *dev; void *dev_private; };
struct msm_commit { struct drm_device *dev; bool power_ref; };
struct drm_gem_object { struct drm_device *dev; size_t size; bool import_attach; };
struct scatterlist { u64 addr; u32 len; };
struct sg_table { struct scatterlist *sgl; unsigned int nents, orig_nents; };
struct msm_gem_object {
    struct drm_gem_object base;
    struct page **pages;
    struct sg_table *sgt;
    struct device *aspace, *local_dma_dev;
    bool vram_node;
    u32 flags;
};
#define to_msm_bo(p) ((struct msm_gem_object *)(p))
#define msm_gem_get_aspace_device(p) (p)
#define sg_dma_address(sg) ((sg)->addr)
#define sg_dma_len(sg) ((sg)->len)
#define for_each_sg(list, sg, n, i) for ((sg)=(list), (i)=0; (i)<(n); ++(i), ++(sg))
#define get_pages_vram(o, n) (abort(), NULL)
#define put_pages_vram(o) abort()

static struct device owner;
static struct msm_drm_private display_priv;
static struct drm_device drm = { .dev = &owner, .dev_private = &display_priv };
static struct page *pages[3];
static struct scatterlist segments[3];
static int mapped, page_gets, page_puts, frees, maps, unmaps, orig;
static bool fail_table;
static unsigned int resulting;
static struct page **drm_gem_get_pages(struct drm_gem_object *o)
{
    ++page_gets;
    return pages;
}
static void drm_gem_put_pages(struct drm_gem_object *o, struct page **p, bool dirty, bool accessed)
{
    CHECK(p == pages && !mapped);
    ++page_puts;
}
static struct sg_table *drm_prime_pages_to_sg(struct drm_device *d, struct page **p, int n)
{
    CHECK(d == &drm && p == pages && n == orig);
    if (fail_table)
        return ERR_PTR(-ENOMEM);
    struct sg_table *t = calloc(1, sizeof(*t));
    CHECK(t);
    *t = (struct sg_table){segments, n, n};
    return t;
}
static void sg_free_table(struct sg_table *t)
{
    CHECK(t->sgl == segments && !mapped);
    ++frees;
}
static void check_args(struct device *d, struct scatterlist *s, int n, int dir)
{
    CHECK(d == &owner && s == segments && n == orig && dir == DMA_BIDIRECTIONAL);
}
static unsigned int dma_map_sg(struct device *d, struct scatterlist *s, int n, int dir)
{
    check_args(d, s, n, dir);
    CHECK(!mapped);
    ++maps;
    mapped = resulting != 0;
    return resulting;
}
static void dma_unmap_sg(struct device *d, struct scatterlist *s, int n, int dir)
{
    check_args(d, s, n, dir);
    CHECK(mapped);
    mapped = 0;
    ++unmaps;
}

/* Deliberately separate device and CPU views to catch stale or early sync. */
static u8 cpu_mem[SZ_4K], dev_mem[SZ_4K];
static bool cpu_owned, published, ordered;
static unsigned int cpu_syncs, dev_syncs, barriers, kicks, fifo, irq, reset;
static u8 sent[SZ_4K * 2];
static size_t nsent;
static void dma_sync_sg_for_cpu(struct device *d, struct scatterlist *s, int n, int dir)
{
    check_args(d, s, n, dir);
    CHECK(mapped && !cpu_owned && !published);
    ++cpu_syncs;
    memcpy(cpu_mem, dev_mem, sizeof(cpu_mem));
    cpu_owned = true;
}
static void dma_sync_sg_for_device(struct device *d, struct scatterlist *s, int n, int dir)
{
    check_args(d, s, n, dir);
    CHECK(mapped && cpu_owned && !published);
    ++dev_syncs;
    memcpy(dev_mem, cpu_mem, sizeof(dev_mem));
    published = true;
    cpu_owned = false;
}
static void wmb(void)
{
    CHECK(published && !ordered);
    ++barriers;
    ordered = true;
}

enum { MIPI_DSI_RX_ACKNOWLEDGE_AND_ERROR_REPORT = 2, MIPI_DSI_RX_GENERIC_SHORT_READ_RESPONSE_1BYTE = 0x11,
       MIPI_DSI_RX_DCS_SHORT_READ_RESPONSE_1BYTE = 0x21, MIPI_DSI_RX_GENERIC_SHORT_READ_RESPONSE_2BYTE = 0x12,
       MIPI_DSI_RX_DCS_SHORT_READ_RESPONSE_2BYTE = 0x22, MIPI_DSI_RX_GENERIC_LONG_READ_RESPONSE = 0x1a,
       MIPI_DSI_RX_DCS_LONG_READ_RESPONSE = 0x1c,
       MIPI_DSI_GENERIC_READ_REQUEST_0_PARAM = 4, MIPI_DSI_GENERIC_READ_REQUEST_1_PARAM = 0x14,
       MIPI_DSI_GENERIC_READ_REQUEST_2_PARAM = 0x24, MIPI_DSI_DCS_READ = 0x06,
       MIPI_DSI_SET_MAXIMUM_RETURN_PACKET_SIZE = 0x37, DSI_OP_CMD_MODE = 1,
       DSI_OP_VIDEO_MODE };
static bool mipi_dsi_packet_format_is_short(u8 t)
{
    return t == 5 || t == 0x15 || t == MIPI_DSI_DCS_READ ||
           t == MIPI_DSI_SET_MAXIMUM_RETURN_PACKET_SIZE;
}
static bool mipi_dsi_packet_format_is_long(u8 t) { return t == 0x39; }
struct dsi_ctrl_hw;
struct dsi_split_link_config { bool enabled; };
struct common_cfg { struct dsi_split_link_config split_link; };
struct dsi_ctrl_hw_ops {
    void (*kickoff_command)(struct dsi_ctrl_hw *, struct dsi_ctrl_cmd_dma_info *, u32);
    void (*kickoff_command_non_embedded_mode)(struct dsi_ctrl_hw *, struct dsi_ctrl_cmd_dma_info *, u32);
    void (*kickoff_fifo_command)(struct dsi_ctrl_hw *, struct dsi_ctrl_cmd_dma_fifo_info *, u32);
    void (*reset_cmd_fifo)(struct dsi_ctrl_hw *);
    void (*soft_reset)(struct dsi_ctrl_hw *);
    u32 (*log_line_count)(struct dsi_ctrl_hw *, bool);
    void (*splitlink_cmd_setup)(struct dsi_ctrl_hw *, struct common_cfg *, u32);
    void (*init_cmddma_trig_ctrl)(struct dsi_ctrl_hw *, struct common_cfg *);
    void (*reset_trig_ctrl)(struct dsi_ctrl_hw *, struct common_cfg *);
    void (*clear_rdbk_register)(struct dsi_ctrl_hw *);
    u32 (*get_cmd_read_data)(struct dsi_ctrl_hw *, u8 *, u32, u32, u32, u32 *);
};
struct dsi_ctrl_hw { struct dsi_ctrl_hw_ops ops; bool reset_trig_ctrl; };
struct dsi_clk_ctrl_info { int client, clk_type, clk_state; };
struct dsi_ctrl {
    struct dsi_ctrl_hw hw;
    struct { int panel_mode; struct common_cfg common_config; } host_config;
    struct drm_gem_object *tx_cmd_buf;
    void *vaddr;
    u32 cmd_len, cmd_buffer_iova, cmd_trigger_line, cmd_trigger_frame;
    int version;
    bool secure_mode, houji_first_tx, cmd_mode, enable_cmd_dma_stats;
    bool houji_pre_sample;
    u32 houji_pre_status, houji_pre_int, houji_pre_fifo;
    bool post_tx_queued, ctrl_lock, masked, engine;
    u32 pending_cmd_flags;
    ktime_t cmd_success_ts;
    struct drm_device *drm_dev;
    struct { void *priv; int (*dsi_clk_cb)(void *, struct dsi_clk_ctrl_info); } clk_cb;
};
struct dsi_display_ctrl { struct dsi_ctrl *ctrl; };
struct dsi_panel {
    int panel_mode;
    bool esd_recovery_pending;
    struct mipi_dsi_host *host;
    struct dsi_display_mode *cur_mode;
};
struct mipi_dsi_host { struct dsi_display *display; };
struct dsi_display {
    struct dsi_display_ctrl ctrl[2];
    struct dsi_panel *panel;
    int ctrl_count, clk_master_idx, cmd_master_idx;
    struct drm_gem_object *tx_cmd_buf;
    bool queue_cmd_waits, enabled;
};
#define display_for_each_ctrl(i, d) for ((i)=0; (i)<(d)->ctrl_count; ++(i))
#define atomic_set(...) ((void)0)
#define dsi_ctrl_enable_status_interrupt(...) (++irq)
#define reinit_completion(...) ((void)0)
#define dsi_configure_command_scheduling(...) abort()

/* An embedded batch must hold one vote until it is sent or discarded. */
enum { DSI_FIFO_OVERFLOW, DSI_CLK_REQ_DSI_CLIENT, DSI_ALL_CLKS,
       DSI_CTRL_ENGINE_ON, DSI_CTRL_ENGINE_OFF, DSI_CLK_ON, DSI_CLK_OFF };
#define MI_DISPLAY_MODIFY
#define ALIGN(n, a) (((n) + (a) - 1) & ~((a) - 1))
#define DSI_CTRL_WARN(...) ((void)0)
#define DSI_ERR(...) ((void)0)
#define DSI_DEBUG(...) ((void)0)
#define mutex_lock(p) do { CHECK(!*(p)); *(p) = true; } while (0)
#define mutex_unlock(p) do { CHECK(*(p)); *(p) = false; } while (0)
#define atomic_read(p) (*(p))
#define to_dsi_display(h) ((h)->display)
#define phy_pll_bypass(d) false
#define mi_dsi_print_51_backlight_log(...) ((void)0)
#define dsi_host_alloc_cmd_tx_buffer(d) (abort(), -ENOMEM)
#define dsi_ctrl_cmd_tx_trigger(c, f) (abort(), -EIO)
#define dsi_ctrl_clear_dma_status(c) abort()
#define dsi_ctrl_flush_cmd_dma_queue(c) abort()
#define dsi_ctrl_update_state(...) ((void)0)
#define queue_work(...) abort()
#define usleep_range(...) abort()
static unsigned int votes, clocks, engines, pm_gets, pm_puts, waits, fail_engine;
static int pm_error;
static int pm_runtime_resume_and_get(struct device *d)
{
    if (pm_error)
        return pm_error;
    CHECK(d == &owner);
    ++votes;
    ++pm_gets;
    return 0;
}
static int pm_runtime_put_sync(struct device *d)
{
    CHECK(d == &owner && votes && votes > clocks);
    --votes;
    ++pm_puts;
    return 0;
}
static int set_clock(void *priv, struct dsi_clk_ctrl_info info)
{
    CHECK(info.clk_type == DSI_ALL_CLKS && info.client == DSI_CLK_REQ_DSI_CLIENT);
    if (info.clk_state == DSI_CLK_ON) {
        CHECK(votes > clocks);
        ++clocks;
    } else {
        CHECK(clocks > engines);
        --clocks;
    }
    return 0;
}
static void dsi_ctrl_mask_error_status_interrupts(struct dsi_ctrl *c, u32 mask, bool enable)
{
    CHECK(c->ctrl_lock && c->masked != enable && mask == BIT(DSI_FIFO_OVERFLOW));
    c->masked = enable;
}
static int dsi_ctrl_set_cmd_engine_state(struct dsi_ctrl *c, int state, bool unused)
{
    CHECK(c->ctrl_lock && clocks);
    if (state == DSI_CTRL_ENGINE_ON) {
        CHECK(!c->engine && clocks > engines);
        if (pm_gets == fail_engine)
            return -EIO;
        ++engines;
        c->engine = true;
    } else {
        CHECK(c->engine && engines);
        --engines;
        c->engine = false;
    }
    return 0;
}
static void dsi_ctrl_dma_cmd_wait_for_done(struct dsi_ctrl *c)
{
    CHECK(c->engine && ++waits == kicks);
}
static void clear_read(struct dsi_ctrl_hw *hw) {}
static u32 read_data(struct dsi_ctrl_hw *hw, u8 *buf, u32 offset, u32 length, u32 requested, u32 *count)
{
    CHECK(!offset && length == 4 && requested == 1);
    buf[0] = MIPI_DSI_RX_DCS_SHORT_READ_RESPONSE_1BYTE;
    buf[1] = 0xfe;
    return *count = 4;
}

static void emit(const void *src, u32 size)
{
    CHECK(size && size <= SZ_4K && nsent + size <= sizeof(sent));
    memcpy(sent + nsent, src, size);
    nsent += size;
    ++kicks;
}
static bool n3_replay;
static void kick(struct dsi_ctrl_hw *hw, struct dsi_ctrl_cmd_dma_info *cmd, u32 flags)
{
    CHECK(!cpu_owned && published && ordered);
    CHECK(cmd->use_lpm == n3_replay);
    CHECK(cmd->offset == segments[0].addr && flags == DSI_CTRL_CMD_LAST_COMMAND);
    CHECK(cmd->length && cmd->length <= sizeof(dev_mem));
    CHECK(!memcmp(cpu_mem, dev_mem, cmd->length));
    emit(dev_mem, cmd->length);
    published = ordered = false;
}
static void kick_raw(struct dsi_ctrl_hw *hw, struct dsi_ctrl_cmd_dma_info *cmd, u32 flags)
{
    CHECK(cmd->datatype == 0x39 && cmd->length > DSI_EMBEDDED_MODE_DMA_MAX_SIZE_BYTES);
    kick(hw, cmd, flags);
}
static void kick_fifo(struct dsi_ctrl_hw *hw, struct dsi_ctrl_cmd_dma_fifo_info *cmd, u32 flags)
{
    CHECK(!cpu_owned && !published && !ordered);
    CHECK(flags == DSI_CTRL_CMD_LAST_COMMAND && cmd->size <= DSI_CTRL_MAX_CMD_FIFO_STORE_SIZE);
    ++fifo;
    emit(cmd->command, cmd->size);
}
static void reset_fifo(struct dsi_ctrl_hw *hw) { ++reset; }

#include "driver.inc"

static struct msm_gem_object bo;
static struct dsi_ctrl ctrl;
static struct dsi_panel panel = { .panel_mode = DSI_OP_CMD_MODE };
static struct dsi_display disp = { .ctrl = {{&ctrl}}, .ctrl_count = 1, .panel = &panel,
                                   .tx_cmd_buf = &bo.base };
static struct mipi_dsi_host host = { &disp };

static void setup(unsigned int npages)
{
    CHECK(!mapped && !cpu_owned && !published && !ordered);
    orig = npages;
    page_gets = page_puts = frees = maps = unmaps = 0;
    resulting = 1;
    fail_table = false;
    memset(segments, 0, sizeof(segments));
    segments[0] = (struct scatterlist){0x12000, npages * SZ_4K};
    bo = (struct msm_gem_object){
        .base = { .dev = &drm, .size = npages * SZ_4K },
        .aspace = &owner, .flags = MSM_BO_UNCACHED,
    };
    ctrl = (struct dsi_ctrl){
        .hw.ops = {
            .kickoff_command = kick, .kickoff_command_non_embedded_mode = kick_raw,
            .kickoff_fifo_command = kick_fifo, .reset_cmd_fifo = reset_fifo,
            .clear_rdbk_register = clear_read, .get_cmd_read_data = read_data,
        },
        .drm_dev = &drm, .clk_cb.dsi_clk_cb = set_clock,
        .host_config.panel_mode = DSI_OP_CMD_MODE, .version = DSI_CTRL_VERSION_2_8,
        .vaddr = cpu_mem, .cmd_buffer_iova = segments[0].addr, .tx_cmd_buf = &bo.base,
    };
}

static void expect_failure(int expected_maps, int expected_unmaps, int expected_frees)
{
    CHECK(IS_ERR(get_pages(&bo.base)));
    CHECK(!mapped && !bo.pages && !bo.sgt && !bo.local_dma_dev && !(bo.flags & MSM_BO_EXTBUF));
    put_pages(&bo.base);
    CHECK(page_gets == 1 && page_puts == 1 && frees == expected_frees);
    CHECK(maps == expected_maps && unmaps == expected_unmaps);
}
static void acquire(void)
{
    CHECK(get_pages(&bo.base) == pages && get_pages(&bo.base) == pages);
    CHECK(bo.local_dma_dev == &owner && (bo.flags & MSM_BO_EXTBUF));
    CHECK(bo.sgt->nents == resulting && maps == 1 && page_gets == 1);
}
static void release(void)
{
    put_pages(&bo.base);
    put_pages(&bo.base);
    CHECK(!bo.pages && !bo.local_dma_dev && !(bo.flags & MSM_BO_EXTBUF));
    CHECK(!mapped && maps == 1 && unmaps == 1 && frees == 1 && page_puts == 1);
}
static void mapping_tests(void)
{
    setup(3); fail_table = true; expect_failure(0, 0, 0);
    setup(3); bo.aspace = NULL; expect_failure(0, 0, 1);
    setup(3); resulting = 0; expect_failure(1, 0, 1);
    setup(3); segments[0].addr = 0; expect_failure(1, 1, 1);
    setup(3); segments[0].len--; expect_failure(1, 1, 1);
    setup(3); segments[0].addr = BIT_ULL(32) - SZ_4K; expect_failure(1, 1, 1);
    setup(3); segments[0].addr = BIT_ULL(32) - 3 * SZ_4K; acquire(); release();
    setup(3); resulting = 2; segments[0].len = SZ_4K;
    segments[1] = (struct scatterlist){0x14000, SZ_4K * 2};
    expect_failure(1, 1, 1);
    setup(3); bo.flags = MSM_BO_WC; resulting = 2;
    segments[0].len = SZ_4K; segments[1] = (struct scatterlist){0x13000, SZ_4K * 2};
    acquire();
    bo.aspace = NULL; /* teardown must keep using the original mapping device */
    msm_gem_begin_cmd_write(&bo.base);
    msm_gem_sync(&bo.base);
    CHECK(published && !cpu_owned);
    published = false;
    release();
    setup(1); bo.base.import_attach = true; bo.pages = pages;
    CHECK(get_pages(&bo.base) == pages && !maps && !bo.local_dma_dev);
    puts("PASS local DMA map/error/unmap, merged SG entries, 32-bit aperture and imports");
}

static void clear_tx(void)
{
    CHECK(!ctrl.cmd_len && !cpu_owned && !published && !ordered);
    CHECK(!votes && !clocks && !engines && !ctrl.masked && !ctrl.ctrl_lock && !ctrl.post_tx_queued);
    CHECK(pm_gets == pm_puts);
    pm_gets = pm_puts = waits = allocations = fail_at = fail_engine = 0;
    cpu_syncs = dev_syncs = barriers = kicks = fifo = irq = reset = 0;
    nsent = 0;
    memset(dev_mem, 0xaa, sizeof(dev_mem));
    memset(cpu_mem, 0xbb, sizeof(cpu_mem));
}
static void verify(unsigned int count, unsigned int fifo_count, const u8 *expected, size_t length)
{
    CHECK(!ctrl.cmd_len && !cpu_owned && !published && !ordered);
    CHECK(cpu_syncs == count && dev_syncs == count && barriers == count);
    CHECK(kicks == count + fifo_count && fifo == fifo_count && irq == kicks && reset == kicks);
    CHECK(nsent == length && (!length || !memcmp(sent, expected, length)));
}
static int send_cmd(u8 type, const u8 *buf, size_t length, u16 flags)
{
    struct dsi_cmd_desc pkt = { .msg = {
        .type = type, .tx_buf = buf, .tx_len = length, .flags = flags,
    }};
    return dsi_host_transfer_sub(&host, &pkt);
}
static void synthetic_tests(void)
{
    u8 data[SZ_4K];
    for (unsigned int i = 0; i < sizeof(data); ++i)
        data[i] = (u8)(i + 0x51);
    u8 first[] = { 0x51, 0x52, 0x15, 0x80 };
    struct msm_commit a = { .dev = &drm }, b = { .dev = &drm };
    clear_tx();
    CHECK(!msm_commit_get_power(&a) && !a.power_ref && !pm_gets);
    display_priv.phandle.houji_retention = true;
    pm_error = -EIO;
    CHECK(msm_commit_get_power(&a) == -EIO && !a.power_ref && !pm_puts);
    pm_error = 0;
    display_priv.phandle.houji_bus_error = -ETIMEDOUT;
    CHECK(msm_commit_get_power(&a) == -ETIMEDOUT && !a.power_ref);
    msm_commit_put_power(&a);
    CHECK(pm_gets == 1 && pm_puts == 1 && !votes);
    CHECK(send_cmd(0x15, data, 2, 0) == -ETIMEDOUT);
    CHECK(pm_gets == 2 && pm_puts == 2 && !kicks && !clocks && !engines && !cpu_syncs);
    display_priv.phandle.houji_bus_error = 0;
    CHECK(!msm_commit_get_power(&a) && !msm_commit_get_power(&b) && votes == 2);
    msm_commit_put_power(&a);
    msm_commit_put_power(&a);
    CHECK(votes == 1 && !a.power_ref && b.power_ref);
    msm_commit_put_power(&b);
    CHECK(pm_gets == 4 && pm_puts == 4 && !votes);
    puts("PASS blocked commit and DSI on bus error, overlapping votes and retry");
    clear_tx();
    CHECK(!send_cmd(0x15, data, 2, 0));
    verify(1, 0, first, sizeof(first));
    clear_tx();
    CHECK(!send_cmd(0x39, data, 3, MIPI_DSI_MSG_BATCH_COMMAND));
    CHECK(cpu_owned && cpu_syncs == 1 && !dev_syncs && !kicks && ctrl.cmd_len == 8);
    CHECK(!send_cmd(0x15, data, 2, 0));
    const u8 batch[] = {3, 0, 0x39, 0x40, 0x51, 0x52, 0x53, 0xff, 0x51, 0x52, 0x15, 0x80};
    verify(1, 0, batch, sizeof(batch));
    clear_tx();
    CHECK(!send_cmd(0x39, data, 257, 0));
    verify(1, 0, data, 257);
    clear_tx();
    CHECK(send_cmd(0x39, data, SZ_4K, 0) == -ENOTSUPP);
    verify(0, 0, NULL, 0);
    clear_tx();
    ctrl.secure_mode = true;
    CHECK(!send_cmd(0x15, data, 2, MIPI_DSI_MSG_BATCH_COMMAND));
    verify(0, 1, first, sizeof(first));
    clear_tx();
    CHECK(send_cmd(0x39, data, 61, 0) == -ENOTSUPP);
    verify(0, 0, NULL, 0);
    ctrl.secure_mode = false;
    clear_tx();
    struct dsi_cmd_desc read_cmd = { .msg = { .type = MIPI_DSI_DCS_READ,
        .tx_buf = data, .tx_len = 1 }, .ctrl_flags = DSI_CTRL_CMD_READ };
    CHECK(!dsi_set_max_return_size(&ctrl, &read_cmd, 0x104));
    CHECK(cpu_owned && cpu_syncs == 1 && !dev_syncs && !kicks && ctrl.cmd_len == 4);
    dsi_display_set_cmd_tx_ctrl_flags(&disp, &read_cmd);
    CHECK(!dsi_message_tx(&ctrl, &read_cmd));
    const u8 read_bytes[] = {4, 1, 0x37, 0, 0x51, 0, 6, 0xa0};
    verify(1, 0, read_bytes, sizeof(read_bytes));
    puts("PASS single, padded batch, non-embedded, FIFO, size rejection and read prefix");
}
static u8 payload[SZ_4K] = {0x51, 0x52};
static void begin_batch(void)
{
    clear_tx();
    CHECK(!send_cmd(0x15, payload, 2, MIPI_DSI_MSG_BATCH_COMMAND));
    CHECK(cpu_owned && ctrl.cmd_len == 4 && votes == 1 && clocks == 1 && ctrl.masked);
}
static void check_discard(void)
{
    CHECK(!ctrl.cmd_len && !cpu_owned && published && !ordered);
    CHECK(cpu_syncs == 1 && dev_syncs == 1 && !barriers && !kicks && !waits && !irq && !fifo);
    CHECK(pm_gets == 1 && pm_puts == 1 && !votes && !ctrl.masked && !ctrl.post_tx_queued);
    published = false; /* sync without a trigger relinquished CPU ownership */
    clear_tx();
    CHECK(!send_cmd(0x15, payload, 2, 0));
    const u8 fresh[] = {0x51, 0x52, 0x15, 0x80};
    verify(1, 0, fresh, sizeof(fresh));
}
static int read_one(void)
{
    u8 result = 0;
    struct dsi_cmd_desc pkt = { .msg = {
        .type = MIPI_DSI_DCS_READ, .tx_buf = payload, .tx_len = 1,
        .rx_buf = &result, .rx_len = 1,
    }};
    int rc = dsi_host_transfer_sub(&host, &pkt);
    CHECK(rc < 0 ? !result : (rc == 1 && result == 0xfe));
    return rc;
}
static void abort_tests(void)
{
    begin_batch();
    disp.queue_cmd_waits = true;
    CHECK(send_cmd(0x39, payload, 257, 0) == -ENOTSUPP);
    disp.queue_cmd_waits = false;
    check_discard();
    begin_batch();
    CHECK(send_cmd(0x39, payload, SZ_4K, 0) == -ENOTSUPP);
    check_discard();
    begin_batch();
    ctrl.secure_mode = true;
    CHECK(send_cmd(0x15, payload, 2, 0) == -ENOTSUPP);
    ctrl.secure_mode = false;
    check_discard();
    begin_batch();
    CHECK(read_one() == -ENOTSUPP);
    check_discard();
    begin_batch();
    panel.esd_recovery_pending = true;
    CHECK(send_cmd(0x15, payload, 2, 0) == -EAGAIN);
    panel.esd_recovery_pending = false;
    check_discard();
    begin_batch();
    CHECK(send_cmd(0xff, payload, 2, 0) == -EINVAL);
    check_discard();
    for (unsigned int batch = 0; batch < 2; ++batch) {
        begin_batch();
        disp.queue_cmd_waits = true;
        fail_at = 2;
        CHECK(send_cmd(0x15, payload, 2, batch ? MIPI_DSI_MSG_BATCH_COMMAND : 0) == -ENOMEM);
        disp.queue_cmd_waits = false;
        check_discard();
    }
    clear_tx();
    fail_at = 1;
    CHECK(send_cmd(0x15, payload, 2, MIPI_DSI_MSG_BATCH_COMMAND) == -ENOMEM);
    CHECK(!cpu_syncs && !dev_syncs && !waits && !kicks && pm_puts == 1);
    clear_tx();
    fail_at = 2;
    CHECK(read_one() == -ENOMEM); /* maximum-return prefix staged, DCS read failed */
    check_discard();
    clear_tx();
    CHECK(read_one() == 1 && waits == 1 && pm_puts == 1);
    const u8 read_bytes[] = {1, 0, 0x37, 0, 0x51, 0, 6, 0xa0};
    verify(1, 0, read_bytes, sizeof(read_bytes));
    clear_tx();
    for (int i = 0; i < 15; i++)
        CHECK(!send_cmd(0x39, payload, 256, MIPI_DSI_MSG_BATCH_COMMAND));
    CHECK(ctrl.cmd_len == 3900);
    CHECK(send_cmd(0x39, payload, 193, MIPI_DSI_MSG_BATCH_COMMAND) == -ENOTSUPP);
    check_discard();
    clear_tx();
    for (int i = 0; i < 15; i++)
        CHECK(!send_cmd(0x39, payload, 256, MIPI_DSI_MSG_BATCH_COMMAND));
    CHECK(!send_cmd(0x39, payload, 192, 0));
    CHECK(nsent == SZ_4K && sent[3900] == 192 && sent[3903] == 0xc0);
    CHECK(cpu_syncs == 1 && dev_syncs == 1 && kicks == 1 && pm_gets == 1);
    clear_tx();
    CHECK(!send_cmd(0x39, payload, SZ_4K - 4, 0));
    verify(1, 0, payload, SZ_4K - 4);
    clear_tx();
    struct dsi_ctrl slave = ctrl;
    disp.ctrl_count = 2;
    disp.ctrl[1].ctrl = &slave;
    fail_engine = 2;
    CHECK(send_cmd(0x15, payload, 2, MIPI_DSI_MSG_BATCH_COMMAND) == -EIO);
    CHECK(pm_gets == 2 && pm_puts == 2 && !slave.engine && !slave.masked && !kicks && !waits);
    clear_tx();
    CHECK(send_cmd(0x39, payload, 257, 0) == -ENOTSUPP);
    CHECK(pm_gets == 2 && pm_puts == 2 && !slave.engine && !slave.masked && !kicks && !waits);
    disp.ctrl_count = 1;
    disp.ctrl[1].ctrl = NULL;
    puts("PASS mixed-mode rejection, failed packet/read, ESD cancellation, 4K limit and vote balance");
}
static unsigned int traces, packets, transactions, startups;

/* Replay the first two LP batches without clearing the host between them. */
enum dsi_cmd_set_type { DSI_CMD_SET_MI_ROUND_CORNER_ON, DSI_CMD_SET_ON, DSI_CMD_SET_VID_SWITCH_OUT };
enum dsi_cmd_set_state { DSI_CMD_SET_STATE_LP };
struct dsi_cmd_set {
    struct dsi_cmd_desc *cmds;
    u32 count;
    enum dsi_cmd_set_state state;
};
struct mode_info { struct dsi_cmd_set cmd_sets[2]; };
struct dsi_display_mode { struct mode_info *priv_info; };

static u32 regs[DSI_VBIF_CTRL / 4 + 1];
static bool mmio_ordered;
static void write_reg(struct dsi_ctrl_hw *hw, u32 reg, u32 value)
{
    CHECK(hw == &ctrl.hw && ctrl.ctrl_lock && ctrl.engine && !cpu_owned && published && ordered);
    CHECK(reg <= DSI_VBIF_CTRL && !(reg % 4));
    if (reg != DSI_CMD_MODE_DMA_SW_TRIGGER) {
        CHECK(!mmio_ordered);
        regs[reg / 4] = value;
        return;
    }
    CHECK(mmio_ordered && value == 1 && kicks < 2 && irq == kicks + 1);
    CHECK(ctrl.houji_first_tx == !!kicks && ctrl.houji_pre_sample);
    CHECK(ctrl.houji_pre_status == 0x20000 && ctrl.houji_pre_int == 0x2000002);
    CHECK(ctrl.houji_pre_fifo == 0x11111010);
    CHECK(regs[DSI_COMMAND_MODE_DMA_CTRL / 4] == (BIT(28) | BIT(26)));
    CHECK(regs[DSI_DMA_FIFO_CTRL / 4] == (BIT(20) | BIT(16) | BIT(2)));
    CHECK(regs[DSI_VBIF_CTRL / 4] == (BIT(5) | 7));
    CHECK(regs[DSI_DMA_CMD_OFFSET / 4] == segments[0].addr);
    u32 len = regs[DSI_DMA_CMD_LENGTH / 4];
    CHECK(len == (kicks ? 432 : 12) && !memcmp(cpu_mem, dev_mem, len));
    emit(dev_mem, len);
    /* Different status on the second kick must not replace the first sample. */
    regs[DSI_STATUS / 4] = 0;
    mmio_ordered = published = ordered = false;
}
#define container_of(ptr, type, field) ((type *)((char *)(ptr) - offsetof(type, field)))
#define DSI_R32(hw, reg) regs[(reg) / 4]
#define DSI_W32(hw, reg, val) write_reg(hw, reg, val)
#define wmb() do { CHECK(!mmio_ordered); mmio_ordered = true; } while (0)
#include "startup.inc"
#undef wmb

static void startup(const u8 *corner, size_t corner_size, const u8 *on, size_t on_size,
                    const u8 *expected_on)
{
    static const u8 expected_corner[] = {
        3, 0, 0x39, 0x40, 0xf0, 0xaa, 0x18, 0xff, 0xb0, 0x80, 0x15, 0x80
    };
    struct dsi_cmd_desc corner_cmds[2] = {0}, on_cmds[36] = {0};
    struct mode_info info = { .cmd_sets = {
        [DSI_CMD_SET_MI_ROUND_CORNER_ON] = {corner_cmds, 2, DSI_CMD_SET_STATE_LP},
        [DSI_CMD_SET_ON] = {on_cmds, 36, DSI_CMD_SET_STATE_LP},
    }};
    struct dsi_display_mode mode = { .priv_info = &info };
    clear_tx();
    CHECK(!dsi_panel_create_cmd_packets((const char *)corner, corner_size, 2, corner_cmds));
    CHECK(!dsi_panel_create_cmd_packets((const char *)on, on_size, 36, on_cmds));
    panel.host = &host;
    panel.cur_mode = &mode;
    ctrl.houji_first_tx = ctrl.houji_pre_sample = false;
    ctrl.houji_pre_status = ctrl.houji_pre_int = ctrl.houji_pre_fifo = 0;
    ctrl.hw.ops.kickoff_command = dsi_ctrl_hw_cmn_kickoff_command;
    memset(regs, 0, sizeof(regs));
    regs[DSI_COMMAND_MODE_DMA_CTRL / 4] = BIT(31) | BIT(30) | BIT(29) | BIT(24);
    regs[DSI_DMA_FIFO_CTRL / 4] = BIT(2);
    regs[DSI_VBIF_CTRL / 4] = BIT(5);
    regs[DSI_STATUS / 4] = 0x20000;
    regs[DSI_INT_CTRL / 4] = 0x2000002;
    regs[DSI_FIFO_STATUS / 4] = 0x11111010;
    CHECK(!dsi_panel_tx_cmd_set(&panel, DSI_CMD_SET_MI_ROUND_CORNER_ON));
    verify(1, 0, expected_corner, sizeof(expected_corner));
    CHECK(ctrl.houji_first_tx && waits == 1 && pm_gets == 1 && pm_puts == 1);
    CHECK(corner_cmds[1].msg.type == 0x15 && corner_cmds[1].msg.flags == 2);
    CHECK(corner_cmds[1].ctrl_flags == 0x60);
    CHECK(!dsi_panel_tx_cmd_set(&panel, DSI_CMD_SET_ON));
    CHECK(nsent == 444 && !memcmp(sent + 12, expected_on, 432));
    CHECK(kicks == 2 && !fifo && irq == 2 && waits == 2 && reset == 2);
    CHECK(cpu_syncs == 2 && dev_syncs == 2 && barriers == 2 && pm_gets == 2 && pm_puts == 2);
    for (unsigned int j = 0; j < 2; ++j) {
        struct dsi_cmd_set *set = &info.cmd_sets[j];
        for (unsigned int i = 0; i < set->count; ++i) {
            struct dsi_cmd_desc *cmd = &set->cmds[i];
            bool last = i == set->count - 1;
            CHECK(cmd->msg.flags == (MIPI_DSI_MSG_USE_LPM | (last ? 0 : MIPI_DSI_MSG_BATCH_COMMAND)));
            CHECK(cmd->ctrl_flags == (DSI_CTRL_CMD_FETCH_MEMORY | (last ? DSI_CTRL_CMD_LAST_COMMAND : 0)));
            kfree(cmd->msg.tx_buf);
        }
    }
    panel.cur_mode = NULL;
    ctrl.hw.ops.kickoff_command = kick;
    clear_tx();
    ++startups;
}

static void replay(const u8 *input, size_t bytes, unsigned int count, const u32 *ends,
                   const u8 *expected, size_t length)
{
    unsigned int batches = 0;
    struct dsi_cmd_desc *cmds = calloc(count, sizeof(*cmds));
    CHECK(cmds);
    clear_tx();
    CHECK(!dsi_panel_create_cmd_packets((const char *)input, bytes, count, cmds));
    for (unsigned int i = 0; i < count; i++) {
        /* All N3 command sets here have dsi_lp_mode, checked in the generator. */
        cmds[i].msg.flags |= MIPI_DSI_MSG_USE_LPM;
        CHECK(!dsi_host_transfer_sub(&host, &cmds[i]));
        CHECK(cmds[i].last_command == !!ends[i]);
        if (ends[i]) {
            ++batches;
            CHECK(nsent == ends[i] && !ctrl.cmd_len && !cpu_owned);
        } else {
            CHECK(ctrl.cmd_len && cpu_owned);
        }
        CHECK(kicks == batches && waits == batches && pm_puts == batches);
        CHECK(pm_gets == batches + !ends[i] && votes == !ends[i]);
        kfree(cmds[i].msg.tx_buf);
    }
    free(cmds);
    verify(batches, 0, expected, length);
    ++traces; packets += count; transactions += batches;
}

int main(void)
{
    mapping_tests();
    setup(1); acquire();
    synthetic_tests();
    abort_tests();
    n3_replay = true;
#include "vectors.inc"
    release();
    CHECK(traces == 12 && startups == 11);
    puts("PASS 11 N3 LP startups, 12-byte round corner then 432-byte ON, B25 MMIO and first sample");
    printf("PASS N3 round corner + 11 on sequences, %u packets in %u DMA submissions\n",
           packets, transactions);
    return 0;
}
