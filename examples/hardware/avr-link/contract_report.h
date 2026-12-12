#ifndef AVR_CONTRACT_REPORT_H
#define AVR_CONTRACT_REPORT_H

void avr_contract_fail(void);

/* Keep assertion strings out of the target's small data space. */
#define CHECK(expression)                                                      \
    do {                                                                       \
        if (!(expression))                                                     \
            avr_contract_fail();                                               \
    } while (0)

#endif
