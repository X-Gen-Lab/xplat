#include "xplat_codec.h"
#include <assert.h>

int main(void) {
    uint_least8_t storage[6] = {0xa5, 0, 0, 0, 0, 0xa5};
    uint_least8_t* wire = storage + 1;
    uint_least32_t result = 0;
    assert(xplat_codec_write(wire, 4, 4, XPLAT_BIG_ENDIAN, 0x89abcdefUL));
    assert(wire[0] == 0x89 && wire[1] == 0xab && wire[2] == 0xcd &&
           wire[3] == 0xef);
    assert(xplat_codec_read(wire, 4, 4, XPLAT_LITTLE_ENDIAN, &result) &&
           result == 0xefcdab89UL);
    assert(xplat_codec_write(wire, 4, 2, XPLAT_LITTLE_ENDIAN, 0xfe01));
    assert(wire[0] == 1 && wire[1] == 0xfe && wire[2] == 0xcd);
    assert(xplat_codec_read(wire, 2, 2, XPLAT_LITTLE_ENDIAN, &result) &&
           result == 0xfe01);
    assert(xplat_codec_write(wire, 1, 1, XPLAT_BIG_ENDIAN, 255));
    assert(!xplat_codec_write(wire, 3, 4, XPLAT_BIG_ENDIAN, 0));
    assert(!xplat_codec_write(wire, 4, 2, XPLAT_BIG_ENDIAN, 65536u));
    assert(!xplat_codec_write(wire, 4, 1, XPLAT_BIG_ENDIAN, 256u));
    assert(!xplat_codec_write(wire, 4, 0, XPLAT_BIG_ENDIAN, 0));
    assert(!xplat_codec_write(wire, 4, 3, XPLAT_BIG_ENDIAN, 0));
    assert(!xplat_codec_write(NULL, 4, 2, XPLAT_BIG_ENDIAN, 0));
    assert(!xplat_codec_read(wire, 1, 2, XPLAT_BIG_ENDIAN, &result));
    assert(!xplat_codec_read(wire, 4, 4, (xplat_byte_order)77, &result));
    assert(!xplat_codec_read(NULL, 4, 4, XPLAT_BIG_ENDIAN, &result));
    assert(!xplat_codec_read(wire, 4, 4, XPLAT_BIG_ENDIAN, NULL));
    assert(result == 0xfe01 && wire[0] == 255 && wire[1] == 0xfe &&
           wire[2] == 0xcd && wire[3] == 0xef);
    assert(storage[0] == 0xa5 && storage[5] == 0xa5);
    return 0;
}
