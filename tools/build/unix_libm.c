/*
 * The C library math the Linux and macOS builds take from the core instead,
 * so they compute what the Windows build computes.
 *
 * GCC (and clang) turn sinf(x) and cosf(x) of the same x into one call to the
 * C library's sincosf (Apple's: __sincosf_stret). The Windows build's comes
 * from mingw-w64, which calls sinf and cosf, and those are the core's own (MSL
 * trigf.c, the game's routines). glibc's and Apple's are their own polynomial
 * and differ from the game's in the last bit now and then, so here sincosf is
 * the mingw-w64 one: the core's sinf, then the core's cosf.
 *
 * Built by tools/build/build_unix.sh only, with -fno-builtin so the compiler
 * does not fuse these two calls back into sincosf.
 */
float sinf(float x);
float cosf(float x);

void sincosf(float x, float* sin_out, float* cos_out)
{
    *sin_out = sinf(x);
    *cos_out = cosf(x);
}

#if defined(__APPLE__)
struct msl_sincosf_pair {
    float sin_value;
    float cos_value;
};

struct msl_sincosf_pair __sincosf_stret(float x)
{
    struct msl_sincosf_pair pair;
    pair.sin_value = sinf(x);
    pair.cos_value = cosf(x);
    return pair;
}

void __sincosf(float x, float* sin_out, float* cos_out)
{
    *sin_out = sinf(x);
    *cos_out = cosf(x);
}
#endif
