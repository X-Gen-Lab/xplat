#include "saturate.h"

int main(void) {
    if (sample_saturate_u8(127) != 127 || sample_saturate_u8(1000) != 255) {
        return 1;
    }
#ifdef CHECK_ADD
    if (sample_add_u8(253, 2) != 255 || sample_add_u8(250, 11) != 255) {
        return 2;
    }
#endif
    return 0;
}
