/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef HOUJI_APP_INFO_H
#define HOUJI_APP_INFO_H

/* Keep the host model aligned with the selected TouchComm headers. */
_Static_assert(MAX_NUM_OBJECTS == 10, "unexpected slot count");
_Static_assert(offsetof(struct tcm_application_info, max_objects) == 36, "slot offset");
_Static_assert(offsetofend(struct tcm_application_info, num_of_image_cols) == 44, "short reply");

/* Require all fields consumed on this path, not optional trailing fields.
 * A controller in raw-report mode need not report any direct slots.
 */
static int houji_check_app_info(const unsigned char *bytes, unsigned int used,
				unsigned int capacity)
{
	const unsigned int slots = offsetof(struct tcm_application_info, max_objects);
	const unsigned int required = offsetofend(struct tcm_application_info, num_of_image_cols);

	if (!bytes || used > capacity || used < required)
		return -EMSGSIZE;
	if ((bytes[slots] | (bytes[slots + 1] << 8)) > MAX_NUM_OBJECTS)
		return -EPROTO;
	return 0;
}
#endif
