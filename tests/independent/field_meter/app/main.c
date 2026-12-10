#include "xp_devices.h"
#include <stdio.h>

int main(void) {
    const unsigned char pulse_samples[] = {0xff, 0x00, 0x01, 0x09, 0x14};
    FILE* samples = tmpfile();
    long first;
    long second;

    if (samples == NULL) {
        return 1;
    }
    if (!xp_devices_init() || fwrite(pulse_samples, 1, sizeof(pulse_samples),
                                     samples) != sizeof(pulse_samples)) {
        fclose(samples);
        return 2;
    }
    first = field_counter_measure(&xp_port_field_reader_first, samples);
    second = field_counter_measure(&xp_port_field_reader_second, samples);
    if (fclose(samples) != 0 || first < 0 || second < 0) {
        return 3;
    }
    printf("meter first=%ld second=%ld\n", first, second);
    return 0;
}
