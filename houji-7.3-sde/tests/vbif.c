// SPDX-License-Identifier: GPL-2.0-only
/* Replay the real driver against a delayed, independently observable AXI ACK. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define pr_info(...) do { if (0) printf(__VA_ARGS__); } while (0)
#define pr_err pr_info
#define pr_err_ratelimited pr_err
#define pr_info_ratelimited pr_info
#include "vbif-regs.inc"
_Static_assert(VBIF_CLKON == 0x4 && VBIF_AXI_HALT_CTRL0 == 0x208 &&
	       VBIF_AXI_HALT_CTRL1 == 0x20c, "unexpected SM8650 VBIF offsets");

struct sde_hw_blk_reg_map {
	u32 clk, req, ack;
	unsigned writes, reads, delay, elapsed;
	bool stuck, drop_req;
};
struct sde_hw_vbif {
	struct sde_hw_blk_reg_map hw;
	int idx;
	bool houji_halt_owned, houji_clk_owned, houji_traced, houji_check_busy;
};

static bool pending;
#define wmb() do { pending = false; } while (0)
#define SDE_REG_READ sde_reg_read
#define SDE_REG_WRITE sde_reg_write

static u32 sde_reg_read(struct sde_hw_blk_reg_map *r, u32 offset)
{
	assert(!pending && ++r->reads < 256);
	if (offset == VBIF_CLKON)
		return r->clk;
	if (offset == VBIF_AXI_HALT_CTRL0)
		return r->req;
	assert(offset == VBIF_AXI_HALT_CTRL1);
	if (!r->stuck && ((r->req ^ r->ack) & 1) && ++r->elapsed >= r->delay) {
		assert(r->clk & 1);
		r->ack ^= 1;
		r->elapsed = 0;
		if (r->drop_req) {
			r->req ^= 1; /* ACK reached target but request changed. */
			r->drop_req = false;
		}
	}
	return r->ack;
}

static void sde_reg_write(struct sde_hw_blk_reg_map *r, u32 offset, u32 value)
{
	assert(offset == VBIF_CLKON || offset == VBIF_AXI_HALT_CTRL0);
	u32 *reg = offset == VBIF_CLKON ? &r->clk : &r->req;
	assert(!((*reg ^ value) & ~BIT(0)));
	if (offset == VBIF_AXI_HALT_CTRL0)
		assert(r->clk & 1);
	else if (!(value & 1))
		assert(!((r->req | r->ack) & 1));
	*reg = value;
	r->writes++;
	pending = true;
}

/* Preserve Linux's argument order. A zero timeout would wait forever. */
#define read_poll_timeout(op, val, cond, delay_us, timeout_us, before, regmap, offset) ({ \
	assert((delay_us) == 100 && (timeout_us) == 4000 && !(before)); \
	assert((offset) == VBIF_AXI_HALT_CTRL1); \
	int result = -ETIMEDOUT; \
	for (int t = 0; t <= (timeout_us); t += (delay_us)) { \
		(val) = op(regmap, offset); \
		if (cond) { result = 0; break; } \
	} \
	result; \
})
#include "vbif.inc"

static struct sde_hw_vbif fresh(bool forced)
{
	/* Nonzero upper bits catch whole-register writes and ACK != 0 tests. */
	return (struct sde_hw_vbif) {
		.hw = { .clk = 0x80000080 | forced, .req = 0x2222,
			.ack = 0x4400, .delay = 4 },
	};
}

static void step(struct sde_hw_vbif *v, bool suspend, int expected)
{
	v->hw.reads = 0;
	int rc = sde_hw_vbif_houji_power(v, suspend);
	assert(!pending && rc == expected);
	if (expected == -ETIMEDOUT)
		assert(v->hw.reads >= 40);
	if (!rc && suspend)
		assert(v->houji_halt_owned && (v->hw.req & v->hw.ack & v->hw.clk & 1));
	if (!rc && !suspend)
		assert(!v->houji_halt_owned && !v->houji_clk_owned);
}

static void cycles(bool forced)
{
	struct sde_hw_vbif v = fresh(forced);
	step(&v, false, 0);
	assert(!v.hw.writes && !v.houji_traced);
	for (int i = 0; i < 16; ++i) {
		v.hw.delay = 1 + i;
		step(&v, true, 0);
		step(&v, true, 0); /* repeated suspend must preserve ownership */
		assert(v.houji_clk_owned == !forced);
		v.hw.clk ^= BIT(8);
		v.hw.req ^= BIT(9);
		step(&v, false, 0);
		assert(v.houji_traced && !(v.hw.req & 1) && !(v.hw.ack & 1));
		assert((v.hw.clk & 1) == forced);
		unsigned writes = v.hw.writes;
		step(&v, false, 0);
		assert(writes == v.hw.writes);
	}
	step(&v, true, 0);
	v.hw = (struct sde_hw_blk_reg_map){0}; /* actual power loss */
	step(&v, false, 0);
	assert(!v.hw.writes && !v.hw.clk);
	step(&v, true, 0);
	step(&v, false, 0);
	assert(!v.hw.clk && !v.hw.req && !v.hw.ack);
}

static void external(bool forced)
{
	for (unsigned bits = 1; bits <= 3; ++bits) {
		struct sde_hw_vbif v = fresh(forced);
		v.hw.req |= bits & 1;
		v.hw.ack |= bits >> 1;
		v.hw.stuck = true;
		step(&v, false, 0);
		step(&v, true, -EBUSY);
		assert(!v.houji_halt_owned && !v.houji_clk_owned);
		step(&v, false, -EBUSY);
		assert(v.houji_check_busy && !v.hw.writes);
		v.hw.req &= ~BIT(0);
		v.hw.ack &= ~BIT(0);
		step(&v, false, 0);
		assert(!v.hw.writes && !v.houji_check_busy);
	}
}

static void retry(bool forced)
{
	struct sde_hw_vbif v = fresh(forced);
	v.hw.stuck = true;
	step(&v, true, -ETIMEDOUT);
	assert(v.houji_halt_owned && (v.hw.req & 1) && !(v.hw.ack & 1));
	step(&v, false, 0); /* withdraw an unacknowledged request */
	assert(!(v.hw.req & 1) && (v.hw.clk & 1) == forced);
	v.hw.stuck = false;
	step(&v, true, 0);
	v.hw.stuck = true;
	step(&v, false, -ETIMEDOUT);
	assert(v.houji_halt_owned && !(v.hw.req & 1) && (v.hw.ack & v.hw.clk & 1));
	v.hw.stuck = false;
	step(&v, false, 0); /* still need to poll ACK when REQ is already low */
	assert(!(v.hw.ack & 1) && (v.hw.clk & 1) == forced);
	step(&v, true, 0);
	v.hw.drop_req = true;
	step(&v, false, -EIO);
	assert(v.houji_halt_owned && (v.hw.clk & 1));
	step(&v, false, 0);
	assert(!((v.hw.req | v.hw.ack) & 1) && (v.hw.clk & 1) == forced);
}

int main(void)
{
	for (int forced = 0; forced <= 1; ++forced) {
		cycles(forced);
		external(forced);
		retry(forced);
	}
	puts("PASS: VBIF cold start, power loss, 32 retained cycles, 6 foreign states and both timeout directions");
	return 0;
}
