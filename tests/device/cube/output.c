#include "xp_output.h"
#include <assert.h>

int ipsr, clock_on, latch = -1, configured;

int main(void) {
    assert(xp_output_write(1) && xp_output_close() && !clock_on);
    ipsr = 15;
    assert(xp_output_open() && !clock_on);
    ipsr = 0;
    assert(!xp_output_open() && configured && !latch);
    assert(xp_output_open() && xp_output_write(2) && !latch);
    assert(!xp_output_write(1) && !xp_output_write(1) && latch);
    ipsr = 15;
    assert(xp_output_write(0) && xp_output_close() && configured && latch);
    ipsr = 0;
    assert(!xp_output_close() && !latch && !configured && clock_on);
    assert(xp_output_close() && !xp_output_open());
    return xp_output_close();
}
