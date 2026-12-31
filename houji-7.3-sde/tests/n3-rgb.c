// SPDX-License-Identifier: GPL-2.0-only
/* Replay the N3 DSC and PPS helpers with and without Android's source SPR. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
#define ARRAY_SIZE(v) (sizeof(v) / sizeof((v)[0]))
#define DIV_ROUND_UP(n, d) (((n) + (d) - 1) / (d))
#define mult_frac(n, m, d) ((n) * (m) / (d))
#define BIT(x) (1U << (x))
#define SDE_ERROR(...) fprintf(stderr, __VA_ARGS__)
#include "n3-dsc.inc"

static void replay(bool rgb)
{
	struct msm_display_dsc_info info = {
		.config = {
			.dsc_version_major = 1, .dsc_version_minor = rgb ? 1 : 2,
			.pic_width = 1200, .pic_height = 2670,
			.slice_width = 600, .slice_height = 30, .slice_count = 2,
			.bits_per_component = 10, .bits_per_pixel = 8 << 4,
			.block_pred_enable = true, .native_422 = !rgb,
		},
		.chroma_format = rgb ? MSM_CHROMA_444 : MSM_CHROMA_422,
		.slice_per_pkt = 2,
	};
	struct drm_dsc_config *d = &info.config;
	char pps[128];

	assert(!sde_dsc_populate_dsc_config(d, 0, N3_42_0D_0A_PANEL_ID));
	assert(d->convert_rgb == rgb && !d->simple_422 && !d->native_420);
	assert(d->slice_chunk_size == 600 && d->line_buf_depth == 11);
	assert(!sde_dsc_populate_dsc_private_params(&info, d->pic_width, true));
	assert(info.bytes_in_slice == 600 && info.bytes_per_pkt == 1200);
	assert(info.pkt_per_line == 1 && info.eol_byte_num == 0);
	assert(info.pclk_per_line == (rgb ? 320 : 480));
	assert(!sde_dsc_create_pps_buf_cmd(&info, pps, 0, sizeof(pps)));
	assert(pps[88] == !rgb);
	if (rgb) {
		for (unsigned i = 0; i < sizeof(pps); i++)
			printf("%02x", (unsigned char)pps[i]);
		putchar('\n');
	}
}

int main(void)
{
	replay(false);
	replay(true);
	return 0;
}
