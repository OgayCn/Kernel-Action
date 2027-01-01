// SPDX-License-Identifier: GPL-2.0-only
/* Synthetic slot patterns. No device data or controller commands. */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#define BOOT_CONFIG_SIZE 8U
#define BOOT_CONFIG_SLOTS 16U
struct tcm_buffer { const unsigned char *buf; unsigned int data_length, buf_size; };
#include "houji-panel-id.h"

int main(void)
{
	unsigned char data[128], out[8];
	struct tcm_buffer b = { data, 128, 128 };

	for (unsigned int mask = 0; mask <= 65535; mask++) {
		int selected = -1;
		memset(data, 0, sizeof(data));
		for (int i = 0; i < 16; i++) {
			if (mask & (1U << i)) {
				memset(data + 8 * i, i + 1, 8);
				selected = i;
			}
		}
		if (selected < 0)
			assert(houji_panel_id(&b, out) == -ENODATA);
		else {
			assert(!houji_panel_id(&b, out));
			assert(!memcmp(out, data + 8 * selected, sizeof(out)));
		}
	}
	for (unsigned int n = 0; n < 256; n++) {
		b.data_length = n;
		b.buf_size = 256;
		assert((houji_panel_id(&b, out) == 0) == (n == 128));
		b.data_length = 128;
		b.buf_size = n;
		assert((houji_panel_id(&b, out) == 0) == (n >= 128));
	}
	b.buf = NULL;
	assert(houji_panel_id(&b, out) == -EMSGSIZE);
	puts("PASS 65536 panel metadata patterns, 512 lengths and missing response");
}
