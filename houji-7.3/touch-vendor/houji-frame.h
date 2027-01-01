/* SPDX-License-Identifier: GPL-2.0-only */
/* Only the observed N3 0xc0 transport layout. No interpretation of touch points. */
#ifndef HOUJI_TOUCH_FRAME_H
#define HOUJI_TOUCH_FRAME_H

#ifndef HOUJI_FRAME_TEST
#include <linux/errno.h>
#include <linux/unaligned.h>
#endif

#define HOUJI_N3_BYTES 1564U
#define HOUJI_N3_PREFIX 24U

static int houji_n3_geometry(const xiaomi_bdata_t *b)
{
	if (b->max_x != 1200 || b->max_y != 2670 || b->super_resolution_factor != 100 ||
	    b->rx_num != 17 || b->tx_num != 38 ||
	    b->special_rx_num != b->rx_num || b->special_tx_num != b->tx_num ||
	    b->frame_data_page_size != 1 || b->frame_data_buf_size != 10 ||
	    b->raw_data_page_size != 5 || b->raw_data_buf_size != 5)
		return -EINVAL;
	return 0;
}

static int houji_n3_check(const u8 *p, unsigned int length, unsigned int received,
			  unsigned int slot)
{
	u32 sum = 0, mix = 0xa55a;
	unsigned int i;

	if (!p || length != HOUJI_N3_BYTES || length > received ||
	    slot < HOUJI_N3_PREFIX || length > slot - HOUJI_N3_PREFIX)
		return -EMSGSIZE;
	if (get_unaligned_le16(p) != 0x5aa5 ||
	    get_unaligned_le16(p + 44) != length || get_unaligned_le16(p + 46) != length ||
	    p[48] != 38 || p[49] != 17 ||
	    get_unaligned_le32(p + 8) != (length - 20) / 4 ||
	    get_unaligned_le32(p + 16) != ~get_unaligned_le32(p + 8) ||
	    get_unaligned_le32(p + 12) != ~get_unaligned_le32(p + 4))
		return -EPROTO;

	for (i = 20; i < length; i += 4) {
		u32 word = get_unaligned_le32(p + i);

		sum += word;
		mix ^= word;
	}
	return sum + mix == get_unaligned_le32(p + 4) ? 0 : -EBADMSG;
}
#endif
