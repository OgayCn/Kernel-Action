/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef HOUJI_TOUCH_PAIR_H
#define HOUJI_TOUCH_PAIR_H

/* Four bounded window sums only. The caller verifies format, continuity,
 * prompt timing and length before passing the candidate main area. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum { TP_PRE, TP_H1, TP_H2, TP_R, TP_WINDOWS, TP_CELLS = 17 * 38 };
enum { TP_NEG = 1, TP_POS = 2, TP_WIDE3 = 4, TP_WIDE6 = 8 };
struct pair_result { unsigned pre, on, off, tail, pair, common; };
struct touch_pair {
    int32_t sum[TP_WINDOWS][TP_CELLS];
    unsigned count[TP_WINDOWS], stage, bad;
};

static inline int tp_invalidate(struct touch_pair *p)
{
    memset(p, 0, sizeof(*p));
    p->bad = 1;
    return -1;
}

/* Begin with a zeroed object. Supply exactly the four selected one-second
 * windows, skipping PRE for the second press as the first R is reused. */
static inline int touch_pair_add(struct touch_pair *p, unsigned phase,
                                 const unsigned char *data)
{
    if (!p || p->bad)
        return -1;
    if (!data || phase >= TP_WINDOWS || phase < p->stage ||
        phase > p->stage + 1 || (phase > p->stage && p->count[p->stage] < 90) ||
        p->count[phase] >= 150)
        return tp_invalidate(p);
    p->stage = phase;
    p->count[phase]++;
    for (int i = 0; i < TP_CELLS; ++i) {
        int x = data[2*i] | ((int)data[2*i+1] << 8);
        p->sum[phase][i] += x < 32768 ? x : x - 65536;
    }
    return 0;
}

static inline int tp_compare(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static inline double tp_median(double *values)
{
    qsort(values, TP_CELLS, sizeof(*values), tp_compare);
    return (values[TP_CELLS/2-1] + values[TP_CELLS/2]) * .5;
}

enum { TP_BASE, TP_ON, TP_HOLD, TP_OFF, TP_TAIL, TP_DIFFS };

static inline double tp_delta(const struct touch_pair *p, unsigned j,
                              const double *mean, int i)
{
    static const int left[] = { TP_PRE, TP_H1, TP_H2, TP_R, TP_R };
    static const int right[] = { -1, TP_PRE, TP_PRE, TP_H2, TP_PRE };
    int l = left[j], r = right[j];
    double a = (double)p->sum[l][i] / p->count[l];
    double b = r < 0 ? mean[i] : (double)p->sum[r][i] / p->count[r];
    return a - b;
}

struct tp_pop { unsigned neg, pos, mid; };

static inline unsigned tp_mask(struct tp_pop v)
{
    return (v.neg >= 3 ? TP_NEG : 0) | (v.pos >= 3 ? TP_POS : 0) |
           (v.mid > 64 ? TP_WIDE3 : 0) | (v.pos + v.neg > 32 ? TP_WIDE6 : 0);
}

static inline int tp_enough(unsigned k, unsigned n)
{
    return k >= 3 && 4*k >= 3*n;
}

/* A small common shift can be missed by the original >8 sigma gate.
 * Distinguish a trend across the selected windows from a pulse. */
static inline unsigned tp_common(const double *g, double scale2)
{
    double a = g[TP_ON], h = g[TP_HOLD], b = g[TP_OFF], r = g[TP_TAIL];
    if (a*a < scale2 && h*h < scale2 && b*b < scale2 && r*r < scale2 &&
        g[TP_BASE]*g[TP_BASE] < scale2)
        return 0;
    if (r*r >= scale2 && 16*a*a > scale2 && 16*b*b > scale2) {
        if (r > 0 && a > 0 && b > 0 && h >= a) return 1;
        if (r < 0 && a < 0 && b < 0 && h <= a) return 2;
    }
    if (r*r < scale2 && a*a >= scale2 && h*h >= scale2 && b*b >= scale2 &&
        a*h > 0 && a*b < 0)
        return 3;
    return 4;
}

/* Use the unchanged initial B32 mean and M2. A local mean is not a new
 * noise estimate. Non-overlapping H1 and H2 avoid a shared middle sample
 * inducing an artificial negative correlation between ON and OFF. */
static inline int touch_pair_finish(struct touch_pair *p, const double *mean,
                                    const double *m2, unsigned train,
                                    struct pair_result *out)
{
    double tmp[TP_CELLS], g[TP_DIFFS];
    struct tp_pop pop[TP_DIFFS] = {0};
    unsigned stable[2] = {0}, opposite[2] = {0}, returned[2] = {0};
    if (out) memset(out, 0, sizeof(*out));
    if (!p || p->bad) return -1;
    if (!out || !mean || !m2 || train < 180 || train > 300 || p->stage != TP_R)
        return tp_invalidate(p);
    for (unsigned j = 0; j < TP_WINDOWS; ++j)
        if (p->count[j] < 90 || p->count[j] > 150) return tp_invalidate(p);
    for (int i = 0; i < TP_CELLS; ++i) {
        if (!(mean[i] >= -32768. && mean[i] <= 32767. &&
              m2[i] >= 0 && m2[i] <= 4294967296. * train))
            return tp_invalidate(p);
        tmp[i] = m2[i] / (train - 1) + 4.;
    }
    double scale2 = tp_median(tmp);
    for (unsigned j = 0; j < TP_DIFFS; ++j) {
        for (int i = 0; i < TP_CELLS; i++) tmp[i] = tp_delta(p, j, mean, i);
        g[j] = tp_median(tmp);
    }
    for (int i = 0; i < TP_CELLS; i++) {
        double v = m2[i] / (train - 1) + 4.;
        int sign[TP_DIFFS] = {0}, residual = 0;
        for (unsigned j = 0; j < TP_DIFFS; j++) {
            double d = tp_delta(p, j, mean, i) - g[j];
            int mid = d*d >= 9*v;
            pop[j].mid += mid;
            if (j == TP_TAIL) residual = mid;
            if (d*d >= 36*v) {
                sign[j] = d < 0 ? -1 : 1;
                if (d < 0) pop[j].neg++;
                else pop[j].pos++;
            }
        }
        if (!sign[TP_ON] || sign[TP_ON] != sign[TP_HOLD]) continue;
        unsigned side = sign[TP_ON] > 0;
        stable[side]++;
        if (sign[TP_OFF] != -sign[TP_ON]) continue;
        opposite[side]++;
        if (!residual) returned[side]++;
    }
    out->pre = tp_mask(pop[TP_BASE]);
    out->on = tp_mask(pop[TP_ON]);
    out->off = tp_mask(pop[TP_OFF]);
    out->tail = tp_mask(pop[TP_TAIL]);
    unsigned total = pop[TP_ON].neg + pop[TP_ON].pos;
    unsigned side = pop[TP_ON].pos > pop[TP_ON].neg;
    out->pair = !(out->on & (TP_NEG | TP_POS)) ? 0 :
                !tp_enough(stable[side], total) ? 1 :
                !tp_enough(opposite[side], total) ? 2 :
                !tp_enough(returned[side], total) ? 3 : 4;
    out->common = tp_common(g, scale2);
    /* R is the next PRE. No other per-channel sum survives this step. */
    memcpy(p->sum[TP_PRE], p->sum[TP_R], sizeof(p->sum[TP_PRE]));
    p->count[TP_PRE] = p->count[TP_R];
    for (unsigned j = TP_H1; j < TP_WINDOWS; j++) {
        memset(p->sum[j], 0, sizeof(p->sum[j]));
        p->count[j] = 0;
    }
    p->stage = TP_H1;
    return 0;
}

#endif
