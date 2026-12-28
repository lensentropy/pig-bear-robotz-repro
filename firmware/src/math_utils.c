/*
 * math_utils.c — self-contained float helpers (no libm dependency).
 */
#include "math_utils.h"

union pb_float_bits {
    float f;
    uint32_t u;
};

float pb_fabsf(float x)
{
    union pb_float_bits v;
    v.f = x;
    v.u &= 0x7FFFFFFFu;
    return v.f;
}

float pb_sqrtf(float x)
{
    if (!(x > 0.0f)) {
        return 0.0f;
    }
    /* Fast bit-level initial guess (max ~3.5 % error), then Newton-Raphson. */
    union pb_float_bits v;
    v.f = x;
    v.u = 0x1FBB67A3u + (v.u >> 1);
    float y = v.f;
    for (int i = 0; i < 4; ++i) {
        y = 0.5f * (y + x / y);
    }
    return y;
}

static float pb_atan_unit(float z)
{
    /* |z| <= 1; degree-9 odd minimax-style polynomial, max err ~3e-5 rad */
    const float z2 = z * z;
    float poly = 0.0208351f;
    poly = poly * z2 - 0.0851330f;
    poly = poly * z2 + 0.1801410f;
    poly = poly * z2 - 0.3302995f;
    poly = poly * z2 + 0.9998660f;
    return z * poly;
}

float pb_atan2f(float y, float x)
{
    if (x == 0.0f && y == 0.0f) {
        return 0.0f;
    }
    const float ax = pb_fabsf(x);
    const float ay = pb_fabsf(y);
    float r;
    if (ax >= ay) {
        r = pb_atan_unit(ay / ax);
    } else {
        r = 1.57079632679f - pb_atan_unit(ax / ay);
    }
    if (x < 0.0f) {
        r = 3.14159265359f - r;
    }
    if (y < 0.0f) {
        r = -r;
    }
    return r;
}

float pb_fmodf_360(float deg)
{
    while (deg > 180.0f) {
        deg -= 360.0f;
    }
    while (deg <= -180.0f) {
        deg += 360.0f;
    }
    return deg;
}
