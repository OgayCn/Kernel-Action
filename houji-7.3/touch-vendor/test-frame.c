// SPDX-License-Identifier: GPL-2.0-only
/* Synthetic frames only. */
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define HOUJI_FRAME_TEST
typedef uint32_t u32;
typedef uint8_t u8;
static uint16_t get_unaligned_le16(const u8 *p) { return p[0] | p[1] << 8; }
static u32 get_unaligned_le32(const u8 *p)
{
	return get_unaligned_le16(p) | (u32)get_unaligned_le16(p + 2) << 16;
}
typedef struct {
	int max_x, max_y, super_resolution_factor;
	int rx_num, tx_num, special_rx_num, special_tx_num;
	int frame_data_page_size, frame_data_buf_size, raw_data_page_size, raw_data_buf_size;
} xiaomi_bdata_t;
#include "houji-frame.h"
#define MAX_NUM_OBJECTS 10
#define offsetofend(t, f) (offsetof(t, f) + sizeof(((t *)0)->f))
struct tcm_application_info {
	u8 prefix[36], max_objects[2], buttons[2], rows[2], num_of_image_cols[2], extra[4];
};
#include "houji-app-info.h"

static void app_info(void)
{
	u8 reply[48] = {0};

	assert(houji_check_app_info(NULL, 48, 48) == -EMSGSIZE);
	for (unsigned int cap = 0; cap <= sizeof(reply); cap++)
		for (unsigned int len = 0; len <= sizeof(reply); len++)
			assert(houji_check_app_info(reply, len, cap) ==
			       (len >= 44 && len <= cap ? 0 : -EMSGSIZE));
	for (unsigned int slots = 0; slots <= UINT16_MAX; slots++) {
		reply[36] = slots;
		reply[37] = slots >> 8;
		assert(houji_check_app_info(reply, 44, 48) == (slots <= 10 ? 0 : -EPROTO));
	}
	puts("PASS 2401 application info lengths and capacities, 65536 slot counts");
}

static void geometry(void)
{
	xiaomi_bdata_t b = {1200, 2670, 100, 17, 38, 17, 38, 1, 10, 5, 5};
	int *fields[] = {
		&b.max_x, &b.max_y, &b.super_resolution_factor,
		&b.rx_num, &b.tx_num, &b.special_rx_num, &b.special_tx_num,
		&b.frame_data_page_size, &b.frame_data_buf_size,
		&b.raw_data_page_size, &b.raw_data_buf_size,
	};

	assert(!houji_n3_geometry(&b));
	for (size_t i = 0; i < sizeof(fields) / sizeof(fields[0]); i++) {
		int original = *fields[i];
		int invalid[] = {INT_MIN, -1, 0, original + 1, original + 256,
				 original + 65536, INT_MAX};

		for (size_t j = 0; j < sizeof(invalid) / sizeof(invalid[0]); j++) {
			*fields[i] = invalid[j];
			assert(houji_n3_geometry(&b) == -EINVAL);
		}
		*fields[i] = original;
	}
	assert(!houji_n3_geometry(&b));
	puts("PASS N3 dimensions and 77 invalid pre-conversion values");
}

static void put32(u8 *p, u32 v)
{
	for (unsigned int i = 0; i < 4; i++)
		p[i] = v >> (8 * i);
}
static void stamp(u8 *p)
{
	u32 sum = 0, mix = 0xa55a;

	for (unsigned int i = 20; i < 1564; i += 4) {
		sum += get_unaligned_le32(p + i);
		mix ^= get_unaligned_le32(p + i);
	}
	put32(p + 4, sum + mix);
	put32(p + 12, ~(sum + mix));
}
int main(void)
{
	u8 bytes[1568];
	static const unsigned int fields[] = {0, 1, 4, 8, 12, 16, 44, 45, 46, 47, 48, 49};
	geometry();
	app_info();

	for (unsigned int align = 0; align < 4; align++) {
		u8 *p = bytes + align;

		memset(bytes, 0, sizeof(bytes));
		put32(p, 0x5aa5);
		put32(p + 8, 386);
		put32(p + 16, ~386U);
		put32(p + 44, 1564U | 1564U << 16);
		p[48] = 38;
		p[49] = 17;
		for (unsigned int i = 64; i < 1564; i += 4)
			put32(p + i, i * 100000003U);
		stamp(p);
		assert(!houji_n3_check(p, 1564, 1564, 1588));
		assert(!houji_n3_check(p, 1564, 4096, 4096));
		for (unsigned int i = 0; i <= 4096; i++) {
			assert((houji_n3_check(p, i, 4096, 4096) == 0) == (i == 1564));
			assert((houji_n3_check(p, 1564, i, 4096) == 0) == (i >= 1564));
			assert((houji_n3_check(p, 1564, 1564, i) == 0) == (i >= 1588));
		}
		assert(houji_n3_check(NULL, 1564, 1564, 4096) == -EMSGSIZE);
		assert(houji_n3_check(p, UINT32_MAX, UINT32_MAX, UINT32_MAX) == -EMSGSIZE);
		for (unsigned int j = 0; j < sizeof(fields) / sizeof(fields[0]); j++) {
			p[fields[j]] ^= 1;
			assert(houji_n3_check(p, 1564, 1564, 4096) == -EPROTO);
			p[fields[j]] ^= 1;
		}
		p[49] = 18;
		p[48] = 40;
		stamp(p);
		assert(houji_n3_check(p, 1564, 1564, 4096) == -EPROTO);
		p[49] = 17;
		p[48] = 38;
		stamp(p);
		put32(p + 4, get_unaligned_le32(p + 4) + 1);
		put32(p + 12, ~get_unaligned_le32(p + 4));
		assert(houji_n3_check(p, 1564, 1564, 4096) == -EBADMSG);
	}
	puts("PASS 49164 length/receive/slot cases, 4 alignments, metadata, shape and checksum");
}
