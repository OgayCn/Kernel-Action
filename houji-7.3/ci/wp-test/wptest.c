// SPDX-License-Identifier: GPL-2.0-only
/* CI only: send WRITE(10) through SG_IO to a QEMU disk, below the block layer's read-only flag. */
#include <fcntl.h>
#include <scsi/sg.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>

int main(void)
{
	static unsigned char data[4096], sense[32], inq[96];
	unsigned char inquiry[6] = { 0x12, 0, 0, 0, sizeof(inq), 0 };
	unsigned char write10[10] = { 0x2a, 0, 0, 0, 0, 0, 0, 0, 1, 0 };
	struct sg_io_hdr h = { .interface_id = 'S', .cmd_len = 6, .cmdp = inquiry,
		.dxfer_direction = SG_DXFER_FROM_DEV, .dxfer_len = sizeof(inq), .dxferp = inq,
		.sbp = sense, .mx_sb_len = sizeof(sense), .timeout = 10000 };
	int fd = open("/dev/sda", O_RDONLY), key;

	if (fd < 0 || ioctl(fd, SG_IO, &h) < 0 || memcmp(inq + 8, "QEMU", 4)) {
		puts("wptest: not a QEMU disk, refusing");
		return 2;
	}
	h.cmd_len = sizeof(write10);
	h.cmdp = write10;
	h.dxfer_direction = SG_DXFER_TO_DEV;
	h.dxfer_len = sizeof(data);
	h.dxferp = data;
	memset(sense, 0, sizeof(sense));
	if (ioctl(fd, SG_IO, &h) < 0) {
		perror("wptest: SG_IO");
		return 2;
	}
	key = (sense[0] & 0x7f) >= 0x72 ? sense[1] & 0xf : sense[2] & 0xf;
	printf("wptest: status %d sense key %d\n", h.status, key);
	return !(h.status && key == 7);
}
