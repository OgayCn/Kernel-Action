// SPDX-License-Identifier: GPL-2.0-only
/*
 * Synthetic aggregate experiment only. No sensor, file or external input.
 * Never prints individual channel values.
 */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "touch-pair.h"
enum { N = TP_CELLS, PARTS = TP_WINDOWS };
struct phases {
    double mean[PARTS][N], var[N];
};
enum pairing { WEAK, UNSTABLE, NO_REVERSE, REVERSED, RETURNED };
enum drift { SMALL, UP, DOWN, PULSE, OTHER };
/* Synthetic group means expressed in scale units. No temporal samples. */
static void shift(struct phases *f, int start, int n, double a, double b, double c, double e)
{
    const double x[] = { a, b, c, e };
    for (int i = start; i < start+n; i++)
        for (int j = 0; j < PARTS; j++)
            f->mean[j][i] += x[j]*sqrt(f->var[i] + 4.);
}

static unsigned rng = 7;
static double noise(void)
{
    rng = 1664525u * rng + 1013904223u;
    return (double)(rng >> 8) / 16777216. - .5;
}

enum { IDLE, PRESS, POSITIVE, PRIOR, SLOW, DRIFT, WIDE3, WIDE6, RESIDUAL,
       REBOUND, SINGLE_HALF, UNRELATED, GLOBAL_PULSE, MIRROR, COUNT };
static const char *names[] = {
    "quiet", "negative", "positive", "prior-shift", "slow-common", "spatial-drift",
    "moderate-wide", "strong-wide", "held-residual", "overshoot", "first-half-only",
    "unrelated-change", "common-pulse", "cue-artifact"
};

static struct pair_result simulate(int kind)
{
    struct phases f = {0};
    for (int i = 0; i < N; i++) {
        f.var[i] = 5;
        for (int j = 0; j < PARTS; j++) f.mean[j][i] = .6 * noise();
    }
    switch (kind) {
    case PRIOR: shift(&f, 80, 90, -5,-5,-5,-5); /* fall through */
    case PRESS: case MIRROR: shift(&f, 0, 9, 0,-12,-12,0); break;
    case POSITIVE: shift(&f, 0, 9, 0,12,12,0); break;
    case SLOW: shift(&f, 0, N, 0,1,2,3); break;
    case DRIFT: shift(&f, 0, 90, 0,-4,-8,-12); break;
    case WIDE3: shift(&f, 0, 90, 0,-4,-4,0); break;
    case WIDE6: shift(&f, 0, 45, 0,-12,-12,0); break;
    case RESIDUAL: shift(&f, 0, 9, 0,-12,-12,-12); break;
    case REBOUND: shift(&f, 0, 9, 0,-12,-12,5); break;
    case SINGLE_HALF: shift(&f, 0, 9, 0,-12,0,0); break;
    case UNRELATED:
        shift(&f, 0, 9, 0,-12,-12,-12);
        shift(&f, 30, 9, 0,0,0,12); break;
    case GLOBAL_PULSE: shift(&f, 0, N, 0,-2,-2,0); break;
    }
    struct touch_pair pair = {0};
    struct pair_result r;
    double mean[N] = {0}, m2[N];
    unsigned char block[2*N];
    for (int i = 0; i < N; i++) m2[i] = f.var[i] * 237;
    for (unsigned j = 0; j < TP_WINDOWS; ++j) {
        /* Synthetic ensemble values, rounded independently. No samples retained. */
        for (unsigned k = 0; k < 119; ++k) {
            for (int i = 0; i < N; i++) {
                double x = f.mean[j][i] + noise()*3.;
                uint16_t v = (uint16_t)(int)(x < 0 ? x-.5 : x+.5);
                block[2*i] = (unsigned char)v;
                block[2*i+1] = (unsigned char)(v >> 8);
            }
            assert(!touch_pair_add(&pair, j, block));
        }
    }
    assert(!touch_pair_finish(&pair, mean, m2, 238, &r));
    memset(&pair, 0, sizeof(pair));
    return r;
}

static void put(struct touch_pair *p, unsigned step, int value, int count)
{
    unsigned char block[2*N] = {0};
    for (int i = 0; i < 9; ++i) {
        block[2*i] = (unsigned char)value;
        block[2*i+1] = (unsigned char)((uint16_t)value >> 8);
    }
    for (int i = 0; i < count; ++i)
        assert(!touch_pair_add(p, step, block));
}

static void boundaries(void)
{
    struct touch_pair p = {0};
    struct pair_result r = {0};
    double mean[N] = {0}, m2[N] = {0};
    unsigned char zeros[2*N] = {0};
    put(&p, TP_PRE, 0, 90);
    put(&p, TP_H1, -32768, 150);
    put(&p, TP_H2, -32768, 119);
    put(&p, TP_R, -32768, 119);
    assert(!touch_pair_finish(&p, mean, m2, 180, &r));
    assert(r.on == TP_NEG && r.off == 0 && r.tail == TP_NEG && r.pair == NO_REVERSE);
    assert(p.count[TP_PRE] == 119 && p.sum[TP_PRE][0] == -32768*119);
    for (int j = TP_H1; j < TP_WINDOWS; j++) {
        assert(!p.count[j]);
        for (int i = 0; i < N; i++) assert(!p.sum[j][i]);
    }
    put(&p, TP_H1, 32767, 90);
    put(&p, TP_H2, 32767, 150);
    put(&p, TP_R, -32768, 120);
    assert(!touch_pair_finish(&p, mean, m2, 300, &r));
    assert(r.pre == TP_NEG && r.on == TP_POS && r.off == TP_NEG &&
           !r.tail && r.pair == RETURNED);
    assert(touch_pair_add(&p, TP_PRE, zeros) && p.bad);
    assert(touch_pair_finish(&p, mean, m2, 238, &r));
    assert(!r.pre && !r.on && !r.off && !r.tail && !r.pair && !r.common);

    p = (struct touch_pair){0};
    put(&p, TP_PRE, 0, 89);
    assert(touch_pair_add(&p, TP_H1, zeros) && p.bad);
    p = (struct touch_pair){0};
    put(&p, TP_PRE, 0, 150);
    assert(touch_pair_add(&p, TP_PRE, zeros) && p.bad);
    p = (struct touch_pair){0};
    put(&p, TP_PRE, 0, 119);
    assert(touch_pair_add(&p, TP_H2, zeros) && p.bad);
    for (int j = 0; j < 6; j++) {
        p = (struct touch_pair){0};
        for (int k = TP_PRE; k <= TP_R; k++)
            put(&p, k, 0, k == TP_R && j == 0 ? 89 : 119);
        mean[0] = j == 3 ? NAN : 0;
        m2[0] = j == 4 ? -1 : j == 5 ? INFINITY : 0;
        assert(touch_pair_finish(&p, mean, m2, j == 1 ? 179 : j == 2 ? 301 : 238, &r));
        assert(p.bad);
    }
    assert(tp_mask((struct tp_pop){32,0,64}) == 1);
    assert(tp_mask((struct tp_pop){33,0,64}) == 9);
    assert(tp_mask((struct tp_pop){31,2,65}) == 13);
    assert(tp_mask((struct tp_pop){31,3,65}) == 15);
    assert(tp_enough(3,4) && !tp_enough(2,3) && !tp_enough(3,5));
    puts("PASS reuse, reset, sign limits, thresholds, timing and invalid baseline");
}

int main(void)
{
    setbuf(stdout, NULL);
    boundaries();
    const char *pairs[] = {"weak","unstable","no-reverse","reversed","returned"};
    const char *drifts[] = {"small","up","down","pulse","other"};
    const struct pair_result want[] = {
        {0,0,0,0,WEAK,SMALL}, {0,1,2,0,RETURNED,SMALL}, {0,2,1,0,RETURNED,SMALL},
        {4,1,2,0,RETURNED,SMALL}, {0,0,0,0,WEAK,UP}, {0,4,4,5|8,WEAK,SMALL},
        {0,4,4,0,WEAK,SMALL}, {0,9,10,0,RETURNED,SMALL},
        {0,1,0,1,NO_REVERSE,SMALL}, {0,1,2,0,REVERSED,SMALL},
        {0,1,0,0,UNSTABLE,SMALL}, {0,1,2,3,NO_REVERSE,SMALL},
        {0,0,0,0,WEAK,PULSE}, {0,1,2,0,RETURNED,SMALL}
    };
    for (int k = 0; k < COUNT; k++) {
        for (int t = 0; t < 32; t++) {
            struct pair_result r = simulate(k), w = want[k];
            if (t == 0)
                printf("%s pre=%u on=%u off=%u tail=%u pair=%s common=%s\n",
                       names[k], r.pre,r.on,r.off,r.tail,pairs[r.pair],drifts[r.common]);
            assert(r.pre == w.pre && r.on == w.on && r.off == w.off &&
                   r.tail == w.tail && r.pair == w.pair && r.common == w.common);
        }
    }
    printf("PASS %d synthetic phase-mean cases\n", 32*COUNT);
}
