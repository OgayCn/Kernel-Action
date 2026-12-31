/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * A short, prompted S3910P sensor experiment, not an input device.
 * Only keep per-channel running moments while the text test is active.
 * No per-frame storage, positions, tracking, or events sent to userspace.
 *
 * HTRF envelope: houji_tcm.c. N3 length, geometry and header cross-check:
 * https://github.com/yoni13/armada-houji/blob/6f17c4be0ca56a908c929c87ef1c50c3ddd29995/ports/houji/touch/native/stock-core.c#L414-L432
 * Candidate mutual array follows the 64-byte header. The layout is a
 * hypothesis. A change in level alone does not establish touch coordinates.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum { ROWS = 17, COLS = 38, CELLS = ROWS * COLS, PAYLOAD = 1564,
       HTRF = 24, RECORD = HTRF + PAYLOAD, PERIODS = 5 };
struct level {
	unsigned int frames, positive, negative, broad, common, peak;
};
struct sensor {
	uint64_t previous_ns;
	uint32_t seq;
	unsigned int received, verified, shape, checksum, lost, timing, train;
	double mean[CELLS], m2[CELLS];
	struct level windows[PERIODS];
};

static uint16_t word16(const unsigned char *p)
{
	return p[0] | (uint16_t)p[1] << 8;
}

static uint32_t word32(const unsigned char *p)
{
	return word16(p) | (uint32_t)word16(p + 2) << 16;
}

static int cmp_double(const void *x, const void *y)
{
	double a = *(const double *)x, b = *(const double *)y;

	return (a > b) - (a < b);
}

static void measure(struct sensor *s, const unsigned char *data, int phase)
{
	double diff[CELLS], sorted[CELLS];
	int training = phase < 0;

	if (training)
		s->train++;
	for (int i = 0; i < CELLS; i++) {
		int raw = word16(data + 2 * i);
		int x = raw < 32768 ? raw : raw - 65536;
		double d = x - s->mean[i];

		if (training) {
			s->mean[i] += d / s->train;
			s->m2[i] += d * (x - s->mean[i]);
		} else {
			diff[i] = sorted[i] = d;
		}
	}
	if (training || s->train < 100)
		return;
	qsort(sorted, CELLS, sizeof(double), cmp_double);
	double common = (sorted[CELLS / 2 - 1] + sorted[CELLS / 2]) / 2;
	struct level *w = s->windows + phase;
	unsigned int pos = 0, neg = 0, moderate = 0;
	double largest = 0, second = 0;
	unsigned int shifted = 0;

	for (int i = 0; i < CELLS; ++i) {
		/* Ignore common-mode offsets. Add a two-count noise floor to
		 * avoid interpreting a single quantization step as a contact. */
		double scale2 = s->m2[i] / (s->train - 1) + 4;
		double d = diff[i] - common;
		double z2 = d * d / scale2;

		if (common * common > 64 * scale2)
			shifted++;
		moderate += z2 >= 9;
		if (z2 >= 36) {
			if (d > 0)
				pos++;
			else
				neg++;
		}
		if (z2 > largest) {
			second = largest;
			largest = z2;
		} else if (z2 > second) {
			second = z2;
		}
	}
	/* Report one coarse peak exponent for the whole window, never the
	 * identity of the strongest sensor or the instant of the peak. */
	unsigned int power = 0;
	while (power < 15 && second >= 4) {
		second /= 4;
		power++;
	}
	if (w->peak < power)
		w->peak = power;
	w->frames++;
	if (shifted > CELLS / 2)
		w->common++;
	if (pos + neg > 32 || moderate > 64) {
		w->broad++;
	} else {
		w->positive += pos >= 3;
		w->negative += neg >= 3;
	}
}

static void observe(struct sensor *s, const unsigned char *raw, size_t bytes, int phase)
{
	const unsigned char zero[6] = { 0 };
	const unsigned char *p;
	uint32_t seq, sum = 0, mix = 0xa55a;
	uint64_t stamp;

	s->received++;
	if (bytes != RECORD || phase < -1 || phase > PERIODS ||
	    memcmp(raw, "HTRF", 4) || word16(raw + 16) != PAYLOAD ||
	    memcmp(raw + 18, zero, sizeof(zero))) {
		s->shape++;
		return;
	}
	seq = word32(raw + 4);
	stamp = word32(raw + 8) | (uint64_t)word32(raw + 12) << 32;
	if (s->previous_ns && seq != s->seq + 1u)
		s->lost++;
	if (!stamp || (s->previous_ns && (stamp <= s->previous_ns ||
	    stamp - s->previous_ns > 50000000)))
		s->timing++;
	s->seq = seq;
	s->previous_ns = stamp;
	p = raw + HTRF;
	if (word16(p) != 0x5aa5 || word16(p + 44) != PAYLOAD || word16(p + 46) != PAYLOAD ||
	    p[48] != COLS || p[49] != ROWS || word32(p + 8) != (PAYLOAD - 20) / 4 ||
	    word32(p + 16) != ~word32(p + 8) || word32(p + 12) != ~word32(p + 4)) {
		s->shape++;
		return;
	}
	for (int i = 20; i < PAYLOAD; i += 4) {
		uint32_t x = word32(p + i);
		sum += x;
		mix ^= x;
	}
	if (sum + mix != word32(p + 4)) {
		s->checksum++;
		return;
	}
	s->verified++;
	if (phase != PERIODS)
		measure(s, p + 64, phase);
}
