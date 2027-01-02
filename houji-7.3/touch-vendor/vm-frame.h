/* SPDX-License-Identifier: GPL-2.0-only */
/* Serialized by the disposable peer's module parameter. No SPI input. */
#include <linux/unaligned.h>
#include <linux/timekeeping.h>

struct tcm_buffer {
	unsigned char *buf;
	unsigned int buf_size, data_length;
};
struct syna_tcm {
	struct tcm_buffer event_data;
	bool fod_finger;
	u64 houji_frame_count;
};
#include "vm-frame.inc"

static int vm_publish(unsigned int index)
{
	static struct syna_tcm input;
	static u8 bytes[HOUJI_N3_BYTES + 1];
	u8 *p = bytes + 1;
	u32 sum = 0, mix = 0xa55a;
	unsigned int i;
	int ret;

	if (input.houji_frame_count != index)
		return -EPROTO;
	for (i = 0; i < HOUJI_N3_BYTES; i++)
		p[i] = i * 17 + index;
	put_unaligned_le16(0x5aa5, p);
	put_unaligned_le32((HOUJI_N3_BYTES - 20) / 4, p + 8);
	put_unaligned_le32(~get_unaligned_le32(p + 8), p + 16);
	put_unaligned_le16(HOUJI_N3_BYTES, p + 44);
	put_unaligned_le16(HOUJI_N3_BYTES, p + 46);
	p[48] = 38;
	p[49] = 17;
	for (i = 20; i < HOUJI_N3_BYTES; i += 4) {
		u32 word = get_unaligned_le32(p + i);

		sum += word;
		mix ^= word;
	}
	put_unaligned_le32(sum + mix, p + 4);
	put_unaligned_le32(~(sum + mix), p + 12);
	input.fod_finger = index & 1;
	input.event_data = (struct tcm_buffer){ p, HOUJI_N3_BYTES - 1, HOUJI_N3_BYTES };
	if (vm_report(&input, ktime_get()) != -EMSGSIZE)
		return -EPROTO;
	input.event_data.buf_size++;
	p[80] ^= 1;
	p[84] ^= 1;
	ret = vm_report(&input, ktime_get());
	p[84] ^= 1;
	p[80] ^= 1;
	if (ret != -EBADMSG || input.houji_frame_count != index)
		return -EPROTO;
	return vm_report(&input, ktime_get());
}
