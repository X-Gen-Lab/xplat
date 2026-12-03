/** \file Consumer boundary tests for the table-driven state machine. */
#include "xplat_fsm.h"
#include <stdio.h>

#define CHECK(expr)                                                            \
    do {                                                                       \
        if (!(expr)) {                                                         \
            fprintf(stderr, "line %d: %s\n", __LINE__, #expr);                 \
            return 1;                                                          \
        }                                                                      \
    } while (0)

int main(void) {
    static const uint8_t transitions[] = {1, XPLAT_FSM_NO_TRANSITION, 1, 0};
    static const uint8_t invalid[] = {0, 2, 1, 0};
    xplat_fsm a = {0}, b = {0};
    CHECK(!xplat_fsm_init(NULL, transitions, 4, 2, 2, 0));
    CHECK(!xplat_fsm_init(&a, NULL, 4, 2, 2, 0));
    CHECK(!xplat_fsm_init(&a, transitions, 4, 0, 2, 0));
    CHECK(!xplat_fsm_init(&a, transitions, 4, 2, 0, 0));
    CHECK(!xplat_fsm_init(&a, transitions, 4, 2, 2, 2));
    CHECK(!xplat_fsm_init(&a, transitions, 3, 2, 2, 0));
    CHECK(!xplat_fsm_init(&a, transitions, 5, 2, 2, 0));
    CHECK(!xplat_fsm_init(&a, transitions, 4, 255, 255, 0));
    CHECK(!xplat_fsm_init(&a, invalid, 4, 2, 2, 0));
    CHECK(!xplat_fsm_step(NULL, 0));
    CHECK(xplat_fsm_init(&a, transitions, 4, 2, 2, 0));
    CHECK(xplat_fsm_init(&b, transitions, 4, 2, 2, 1));
    CHECK(!xplat_fsm_step(&a, 1) && a.state == 0);
    CHECK(!xplat_fsm_step(&a, 2) && a.state == 0);
    CHECK(xplat_fsm_step(&a, 0) && a.state == 1);
    CHECK(xplat_fsm_step(&a, 0) && a.state == 1);
    CHECK(xplat_fsm_step(&b, 1) && b.state == 0 && a.state == 1);
    CHECK(!xplat_fsm_init(&a, invalid, 4, 2, 2, 0) && a.state == 1);
    CHECK(xplat_fsm_step(&a, 1) && a.state == 0);
    printf(
        "PASS FSM transitions, boundaries and isolation; context %zu C bytes\n",
        sizeof a);
    return 0;
}
