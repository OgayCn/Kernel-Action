/* SPDX-License-Identifier: GPL-2.0-only */
/* Consume only a complete panel metadata response. Do not log the identifier. */
static int houji_panel_id(const struct tcm_buffer *buf, unsigned char *id)
{
	unsigned int index;

	if (!buf->buf || buf->data_length != BOOT_CONFIG_SLOTS * BOOT_CONFIG_SIZE ||
	    buf->buf_size < buf->data_length)
		return -EMSGSIZE;

	for (index = BOOT_CONFIG_SLOTS; index; --index) {
		const unsigned char *slot = buf->buf + (index - 1) * BOOT_CONFIG_SIZE;

		if (!slot[0])
			continue;
		memcpy(id, slot, BOOT_CONFIG_SIZE);
		return 0;
	}
	return -ENODATA;
}
