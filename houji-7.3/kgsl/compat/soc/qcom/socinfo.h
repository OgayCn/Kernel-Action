/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _KGSL_COMPAT_SOCINFO_H
#define _KGSL_COMPAT_SOCINFO_H
#include <linux/soc/qcom/socinfo.h>
/* Identification comes from the device tree instead. */
#define SOCINFO_PART_GPU		1
#define SOCINFO_PCODE_UNKNOWN		0
#define SOCINFO_FC_W0			0xe1
#define SOCINFO_FC_SUBPART_RESERVE	0xf1
#define SOCINFO_FC_Y0			0xf1
#define SOCINFO_FC_INT_RESERVE		0x101
static inline u32 socinfo_get_partinfo_chip_id(int part) { return 0; }
static inline u32 socinfo_get_partinfo_vulkan_id(int part) { return 0; }
static inline const char *socinfo_get_partinfo_part_name(int part) { return NULL; }
static inline int socinfo_get_feature_code(void) { return SOCINFO_FC_UNKNOWN; }
static inline int socinfo_get_pcode(void) { return SOCINFO_PCODE_UNKNOWN; }
#endif
