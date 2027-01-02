// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint32_t u32;
struct sde_kms_info { const char *name; };
struct device_node {
	u32 cell;
	int len;
	bool off, fail;
};
static struct device_node nodes[2], *held;

static void of_node_put(struct device_node *np)
{
	assert(held && held == np);
	held = NULL;
}

static struct device_node *next_node(struct device_node *prev, const char *type)
{
	assert(!strcmp(type, "memory"));
	if (prev)
		of_node_put(prev);
	assert(!held);
	if (prev == nodes + 1)
		return NULL;
	held = prev ? prev + 1 : nodes;
	return held;
}

#define for_each_node_by_type(np, type) \
	for (np = next_node(NULL, type); np; np = next_node(np, type))

static bool of_device_is_available(struct device_node *np)
{
	assert(held == np);
	return !np->off;
}

static bool of_find_property(struct device_node *np, const char *key, int *len)
{
	assert(held == np && !np->off && !strcmp(key, "ddr_device_type"));
	*len = np->len;
	return *len >= 0;
}

static int of_property_read_u32(struct device_node *np, const char *key, u32 *v)
{
	assert(held == np && np->len == 4 && !strcmp(key, "ddr_device_type"));
	*v = np->cell;
	return np->fail ? -1 : 0;
}

static void sde_kms_info_add_keystr(struct sde_kms_info *info, const char *key,
		const char *value)
{
	assert(!info->name && !strcmp(key, "DDR version"));
	info->name = value;
}

#include "ddr-version.inc"

int main(void)
{
	const struct device_node cases[] = {
		{0, -1}, {7, 4}, {8, 4}, {9, 4}, {0, 4}, {10, 4},
		{9, 4, true}, {8, 4, false, true}, {8, 0}, {9, 8}, {7, 2},
	};
	const char *labels[] = {NULL, "DDR4", "DDR5", "DDR5X"};
	int n = sizeof(cases) / sizeof(cases[0]);

	for (int a = 0; a < n; a++) {
		for (int b = 0; b < n; b++) {
			struct sde_kms_info info = {0};
			int i = a == 6 ? 0 : a, j = b == 6 ? 0 : b;
			int expected = i && j && i != j ? 0 : i | j;

			nodes[0] = cases[a];
			nodes[1] = cases[b];
			houji_crtc_add_ddr_version(&info);
			assert(!held);
			if (expected >= 1 && expected <= 3)
				assert(info.name && !strcmp(info.name, labels[expected]));
			else
				assert(!info.name);
		}
	}
	printf("PASS %d DDR capability cases, balanced OF references\n", n * n);
	return 0;
}
