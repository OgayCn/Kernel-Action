/* SPDX-License-Identifier: GPL-2.0-only */
/* Independent little-endian reader for synthetic frames on an ARM64 guest. */
#include <stdint.h>
#include <time.h>

static int64_t wall_ns(void)
{
	struct timespec ts;

	CHECK(!clock_gettime(CLOCK_REALTIME, &ts));
	return (int64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

static int64_t check_frame(const unsigned char *slot, unsigned int index,
			   int64_t begin, int64_t end)
{
	struct {
		int64_t time_ns;
		uint64_t number;
		int32_t pressed, tracking;
	} info;
	unsigned char expected[1564];
	uint32_t sum = 0, mix = 0xa55a, word;

	_Static_assert(sizeof(info) == 24, "N3 frame header");
	memcpy(&info, slot, sizeof(info));
	CHECK(info.number == index && info.time_ns >= begin && info.time_ns <= end);
	CHECK(info.pressed == (int32_t)(index % 2) && info.tracking == 0);
	for (size_t i = 0; i < sizeof(expected); i++)
		expected[i] = (unsigned char)(17 * i + index);
	expected[0] = 0xa5;
	expected[1] = 0x5a;
	word = 386;
	memcpy(expected + 8, &word, 4);
	word = ~word;
	memcpy(expected + 16, &word, 4);
	expected[44] = expected[46] = 0x1c;
	expected[45] = expected[47] = 0x06;
	expected[48] = 38;
	expected[49] = 17;
	for (size_t j = 20; j < sizeof(expected); j += 4) {
		memcpy(&word, expected + j, 4);
		sum += word;
		mix ^= word;
	}
	word = sum + mix;
	memcpy(expected + 4, &word, 4);
	word = ~word;
	memcpy(expected + 12, &word, 4);
	CHECK(!memcmp(slot + sizeof(info), expected, sizeof(expected)));
	CHECK(slot[sizeof(info) + sizeof(expected)] == 0);
	return info.time_ns;
}
