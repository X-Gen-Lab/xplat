/* CH32V203C8T6 polling startup. The selected image uses the reset flash alias.
 */
#if !defined(__riscv) || __riscv_xlen != 32 || !defined(__riscv_atomic) ||     \
    !defined(__riscv_muldiv) || !defined(__riscv_compressed) ||                \
    !defined(__riscv_float_abi_soft) || __SIZEOF_INT__ != 4 ||                 \
    __SIZEOF_LONG__ != 4 || __SIZEOF_POINTER__ != 4 || __CHAR_BIT__ != 8 ||    \
    __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "CH32V203 reference requires little-endian RV32IMAC with the ILP32 ABI"
#endif

extern unsigned char __data_load[];
extern unsigned char __data_start[];
extern unsigned char __data_end[];
extern unsigned char __bss_start[];
extern unsigned char __bss_end[];
extern int main(void);
volatile unsigned xp_app_state;
volatile int return_code;

void xplat_ch32_start(void) {
    unsigned char* out;
    const unsigned char* in = __data_load;
    for (out = __data_start; out < __data_end; ++out) {
        *out = *in++;
    }
    for (out = __bss_start; out < __bss_end; ++out) {
        *out = 0;
    }
    xp_app_state = 1;
    return_code = main();
    xp_app_state = 2;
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
