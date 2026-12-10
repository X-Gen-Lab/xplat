/* CH32V203C8T6 polling startup. The selected image uses the reset flash alias.
 */
extern unsigned char __data_load[];
extern unsigned char __data_start[];
extern unsigned char __data_end[];
extern unsigned char __bss_start[];
extern unsigned char __bss_end[];
extern int main(void);

void xplat_ch32_start(void) {
    unsigned char* out;
    const unsigned char* in = __data_load;
    for (out = __data_start; out < __data_end; ++out) {
        *out = *in++;
    }
    for (out = __bss_start; out < __bss_end; ++out) {
        *out = 0;
    }
    (void)main();
    for (;;) {
        __asm__ volatile("wfi");
    }
}

/* These instructions execute before any C function can use the stack or gp. */
__asm__(".section .init,\"ax\",@progbits\n"
        ".globl _start\n"
        "_start:\n"
        ".option push\n"
        ".option norelax\n"
        "la gp, __global_pointer$\n"
        "la sp, __stack_top\n"
        ".option pop\n"
        "j xplat_ch32_start\n"
        ".previous\n");
