/*
 * math_utils.h — tiny libm substitutes so the firmware needs no libm on
 * either the Cortex-M3 target (soft float, -nostdlib) or the host tests.
 */
#ifndef PIGBEAR_MATH_UTILS_H
#define PIGBEAR_MATH_UTILS_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

float pb_fabsf(float x);
float pb_sqrtf(float x);
float pb_atan2f(float y, float x);   /* radians, |error| < 1e-4 rad */
float pb_fmodf_360(float deg);       /* normalise to (-180, 180] */

#ifdef __cplusplus
}
#endif

#endif /* PIGBEAR_MATH_UTILS_H */
