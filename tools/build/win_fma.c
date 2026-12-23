/*
 * fma and fmaf for the Windows build, so the core needs no FMA3 (or AVX) to
 * run and computes the same bits on every x86-64 processor.
 *
 * The core's fused operations (Gekko fmadds/fnmsubs, msl_ppc_fma, the MSL
 * trig polynomials) are written as __builtin_fma/__builtin_fmaf. Built for
 * plain x86-64 those become calls to fma/fmaf, which this file defines ahead
 * of the C runtime's (whose software path, on a processor without FMA3, is
 * not ours to vouch for). A processor with FMA3 and the OS's AVX state gets
 * the hardware instruction; any other gets an exact software result, the
 * correctly rounded a*b+c in round-to-nearest-even, the only rounding mode the
 * core runs in.
 *
 * MSL_SOFT_FMA=1 in the environment takes the software path everywhere (the
 * check that both paths give the same bits on a processor that has FMA3).
 *
 * Built at the baseline: nothing in this file but the two target("fma")
 * functions may use an instruction past SSE2.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static int msl_fma_hardware = -1;

__attribute__((target("fma"))) static double msl_fma_hw(double a, double b, double c)
{
    return __builtin_fma(a, b, c);
}

__attribute__((target("fma"))) static float msl_fmaf_hw(float a, float b, float c)
{
    return __builtin_fmaf(a, b, c);
}

static uint64_t bits_of(double x)
{
    uint64_t u;
    memcpy(&u, &x, sizeof u);
    return u;
}

static double double_of(uint64_t u)
{
    double x;
    memcpy(&x, &u, sizeof x);
    return x;
}

/* a + b rounded to odd: the round-to-nearest sum, moved one step toward the
 * exact sum when that sum was inexact and the nearest is even. The exact
 * error is TwoSum's (exact in round-to-nearest without overflow). */
static double add_round_to_odd(double a, double b)
{
    volatile double s = a + b;              /* volatile: no reassociation */
    double bv = s - a;
    double av = s - bv;
    double e = (a - av) + (b - bv);
    uint64_t u = bits_of(s);
    if (e == 0.0 || (u & 1) || !(s - s == 0.0)) {
        return s;
    }
    /* s is even and nonzero (an inexact sum is never zero) */
    if ((e > 0.0) == (s > 0.0)) {
        u++;
    } else {
        u--;
    }
    return double_of(u);
}

/* float: x*y is exact in binary64, and binary64 rounded to odd and then to
 * binary32 is the single rounding (53 >= 2*24 + 2; Boldo and Melquiond,
 * "Emulation of FMA and correctly rounded sums: proved algorithms using
 * rounding to odd", IEEE Trans. Computers 57(4), 2008). Inf and NaN inputs
 * fall through as the sum does. */
static float msl_fmaf_sw(float x, float y, float z)
{
    double xy = (double) x * (double) y;
    return (float) add_round_to_odd(xy, (double) z);
}

/* double, anywhere else: exact integer arithmetic on the significands. */
typedef unsigned __int128 u128;

static int clz128(u128 v)
{
    uint64_t hi = (uint64_t) (v >> 64);
    if (hi) {
        return __builtin_clzll(hi);
    }
    return 64 + __builtin_clzll((uint64_t) v);
}

/* x = m * 2^e with m < 2^53 (subnormals as they are); finite nonzero only */
static void split(double x, uint64_t* m, int* e)
{
    uint64_t u = bits_of(x);
    int ex = (int) ((u >> 52) & 0x7ff);
    uint64_t f = u & ((UINT64_C(1) << 52) - 1);
    if (ex) {
        *m = f | (UINT64_C(1) << 52);
        *e = ex - 1075;
    } else {
        *m = f;
        *e = -1074;
    }
}

/* sign * (m with a sticky bit below it) * 2^e, rounded to nearest-even binary64.
 * m is nonzero; sticky says some nonzero bits lay below m's last bit. */
static double round_pack(int sign, u128 m, int e, int sticky)
{
    int top = 127 - clz128(m);              /* highest set bit of m */
    int exp = e + top;                      /* value in [2^exp, 2^(exp+1)) */
    int keep;                               /* bits of m kept */
    if (exp >= -1022) {
        keep = 53;
    } else {
        keep = 53 - (-1022 - exp);          /* subnormal: fewer bits */
        if (keep < 0) {
            /* below half the least subnormal: zero (fma never gets here:
             * a nonzero c keeps the sum at least that large) */
            return sign ? -0.0 : 0.0;
        }
    }
    int drop = top + 1 - keep;              /* bits of m below what is kept: < 128 */
    uint64_t q;
    if (drop > 0) {
        q = (uint64_t) (m >> drop);
        u128 rest = m & ((((u128) 1) << drop) - 1);
        u128 half = ((u128) 1) << (drop - 1);
        /* the exact value is q + (rest + a fraction when sticky) / 2^drop */
        if (rest > half || (rest == half && (sticky || (q & 1)))) {
            q++;
        }
        e += drop;
    } else {
        q = (uint64_t) (m << -drop);
        e += drop;
    }
    /* q * 2^e; q < 2^54 after a carry. Build the bits. */
    if (q == 0) {
        return sign ? -0.0 : 0.0;
    }
    int qtop = 63 - __builtin_clzll(q);
    int qexp = e + qtop;
    uint64_t u;
    if (qexp > 1023) {
        u = UINT64_C(0x7ff) << 52;          /* overflow: infinity */
    } else if (qexp >= -1022) {
        /* normal: renormalize to 53 bits (a carry can make 54) */
        if (qtop == 53) {
            q >>= 1;                        /* the dropped bit is 0 after a carry */
        }
        u = ((uint64_t) (qexp + 1023) << 52) | (q & ((UINT64_C(1) << 52) - 1));
    } else {
        /* subnormal: q is the significand at 2^-1074 */
        u = q;
    }
    if (sign) {
        u |= UINT64_C(1) << 63;
    }
    return double_of(u);
}

/* double, inputs and products far from overflow and underflow (every value
 * the game makes): Dekker's exact product, Knuth's exact sum, the two error
 * terms added rounded to odd, then the one rounding (Boldo and Melquiond,
 * the paper above, section 5: RN(a*b + c) for any precision p >= 5 without
 * underflow or overflow). About 3 ns where the integers take 25. */
static int exponent_field(double x)
{
    return (int) ((bits_of(x) >> 52) & 0x7ff);
}

static int moderate(double x)
{
    int e = exponent_field(x);
    return e > 1023 - 400 && e < 1023 + 400;
}

static double fma_emulated(double a, double b, double c)
{
    const double split = 134217729.0;       /* 2^27 + 1 */
    double ca = split * a;
    double ah = ca - (ca - a);
    double al = a - ah;
    double cb = split * b;
    double bh = cb - (cb - b);
    double bl = b - bh;
    double uh = a * b;
    double ul = ((ah * bh - uh) + ah * bl + al * bh) + al * bl;
    double th = c + uh;
    double bv = th - c;
    double av = th - bv;
    double tl = (c - av) + (uh - bv);
    return th + add_round_to_odd(tl, ul);
}

static double msl_fma_sw(double a, double b, double c)
{
    /* anything not a finite nonzero product: the plain sum is exact or the
     * special value fma gives (a zero product is exact; inf and NaN carry) */
    if (!(a - a == 0.0) || !(b - b == 0.0) || a == 0.0 || b == 0.0) {
        return a * b + c;
    }
    if (!(c - c == 0.0)) {
        return c;                           /* finite product + inf/NaN */
    }
    if (c == 0.0) {
        /* exact product nonzero: its rounding, and the sign of a zero it
         * rounds to is the product's (x + 0 keeps x; x + -0 keeps x) */
        volatile double p = a * b;
        return p;
    }
    if (moderate(a) && moderate(b) && moderate(c)) {
        return fma_emulated(a, b, c);
    }
    uint64_t ma, mb, mc;
    int ea, eb, ec;
    split(a, &ma, &ea);
    split(b, &mb, &eb);
    split(c, &mc, &ec);
    int sp = (int) ((bits_of(a) ^ bits_of(b)) >> 63);
    int sc = (int) (bits_of(c) >> 63);
    u128 mp = (u128) ma * mb;               /* < 2^106 */
    int ep = ea + eb;
    /* both as m * 2^e with the top bit at 125 (two bits of headroom) */
    int sh = clz128(mp) - 2;
    mp <<= sh;
    ep -= sh;
    u128 mcc = (u128) mc;
    sh = clz128(mcc) - 2;
    mcc <<= sh;
    ec -= sh;
    /* align the smaller exponent to the larger, the lost bits sticky */
    int sticky = 0;
    int e;
    u128 big, small;
    int sbig, ssmall;
    if (ep >= ec) {
        big = mp; sbig = sp; small = mcc; ssmall = sc; e = ep;
        int d = ep - ec;
        if (d >= 128) {
            sticky = small != 0;
            small = 0;
        } else if (d > 0) {
            sticky = (small & ((((u128) 1) << d) - 1)) != 0;
            small >>= d;
        }
    } else {
        big = mcc; sbig = sc; small = mp; ssmall = sp; e = ec;
        int d = ec - ep;
        if (d >= 128) {
            sticky = small != 0;
            small = 0;
        } else if (d > 0) {
            sticky = (small & ((((u128) 1) << d) - 1)) != 0;
            small >>= d;
        }
    }
    u128 m;
    int sign;
    if (sbig == ssmall) {
        m = big + small;                    /* < 2^127: no overflow */
        sign = sbig;
    } else {
        /* big - (small + sticky fraction): with a sticky remainder the true
         * difference is a little below big - small; one more bit of room
         * keeps that exact for the rounding */
        if (big >= small) {
            m = big - small;
            sign = sbig;
        } else {
            m = small - big;                /* only when the exponents were equal: no sticky */
            sign = ssmall;
        }
        if (sticky) {
            /* the exact value is m - f with 0 < f < 1 (in units of m's last
             * bit): m - 1 plus a nonzero fraction below it */
            m -= 1;
        }
        if (m == 0 && !sticky) {
            return 0.0;                     /* exact cancellation: +0 in round-to-nearest */
        }
    }
    return round_pack(sign, m, e, sticky);
}

/* Which path is chosen once, before the core's first frame (the constructor
 * runs at load, the DLL's as it is loaded): fma and fmaf are then one
 * indirect jump to the chosen function, with no test on each call. A call
 * made before the constructor (another constructor's) goes through the
 * resolver, which chooses then. */
static double msl_fma_resolve(double a, double b, double c);
static float msl_fmaf_resolve(float a, float b, float c);
static double (*msl_fma_impl)(double, double, double) = msl_fma_resolve;
static float (*msl_fmaf_impl)(float, float, float) = msl_fmaf_resolve;

__attribute__((constructor)) static void msl_fma_init(void)
{
    const char* soft = getenv("MSL_SOFT_FMA");
    __builtin_cpu_init();
    msl_fma_hardware = !(soft && soft[0] == '1') &&
                       __builtin_cpu_supports("fma") && __builtin_cpu_supports("avx");
    msl_fma_impl = msl_fma_hardware ? msl_fma_hw : msl_fma_sw;
    msl_fmaf_impl = msl_fma_hardware ? msl_fmaf_hw : msl_fmaf_sw;
}

static double msl_fma_resolve(double a, double b, double c)
{
    msl_fma_init();
    return msl_fma_impl(a, b, c);
}

static float msl_fmaf_resolve(float a, float b, float c)
{
    msl_fma_init();
    return msl_fmaf_impl(a, b, c);
}

double fma(double a, double b, double c)
{
    return msl_fma_impl(a, b, c);
}

float fmaf(float a, float b, float c)
{
    return msl_fmaf_impl(a, b, c);
}

/* the test's handles on both paths */
double msl_fma_software(double a, double b, double c) { return msl_fma_sw(a, b, c); }
float msl_fmaf_software(float a, float b, float c) { return msl_fmaf_sw(a, b, c); }
int msl_fma_uses_hardware(void) { return msl_fma_hardware > 0; }
