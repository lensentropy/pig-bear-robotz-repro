/*
 * string.h — minimal freestanding string declarations for the firmware.
 * On the target the definitions come from src/string_compat.c; host builds
 * link the platform C runtime instead.
 */
#ifndef PIGBEAR_STRING_H
#define PIGBEAR_STRING_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

void *memcpy(void *dst, const void *src, size_t n);
void *memmove(void *dst, const void *src, size_t n);
void *memset(void *dst, int c, size_t n);
int memcmp(const void *a, const void *b, size_t n);
int strcmp(const char *a, const char *b);

#ifdef __cplusplus
}
#endif

#endif /* PIGBEAR_STRING_H */
