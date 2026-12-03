#include <stddef.h>
#include <stdint.h>
#include <string.h>

int memcmp(const void* left, const void* right, size_t n) {
    const unsigned char* a = left;
    const unsigned char* b = right;
    for (size_t i = 0; i < n; ++i) {
        if (a[i] != b[i]) {
            return a[i] - b[i];
        }
    }
    return 0;
}

size_t strlen(const char* text) {
    size_t n = 0;
    while (text[n]) {
        ++n;
    }
    return n;
}

void* memmove(void* output, const void* input, size_t n) {
    unsigned char* dst = output;
    const unsigned char* src = input;
    if ((uintptr_t)dst <= (uintptr_t)src ||
        (uintptr_t)dst - (uintptr_t)src >= n) {
        return memcpy(output, input, n);
    }
    while (n > 0) {
        --n;
        dst[n] = src[n];
    }
    return output;
}
