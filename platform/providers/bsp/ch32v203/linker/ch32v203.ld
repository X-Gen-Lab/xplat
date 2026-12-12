ENTRY(_start)
STACK_RESERVE = 256;
MEMORY {
    FLASH (rx) : ORIGIN = 0x00000000, LENGTH = 64K
    RAM (rwx)  : ORIGIN = 0x20000000, LENGTH = 20K - STACK_RESERVE
    STACK (rw) : ORIGIN = 0x20000000 + 20K - STACK_RESERVE, LENGTH = STACK_RESERVE
}
SECTIONS {
    .text : {
        KEEP(*(.init))
        *(.text .text.*)
        *(.rodata .rodata.* .srodata .srodata.*)
    } > FLASH
    .data : {
        __data_start = .;
        *(.data .data.* .sdata .sdata.*)
        __data_end = .;
    } > RAM AT > FLASH
    __data_load = LOADADDR(.data);
    __global_pointer$ = __data_start + 0x800;
    .bss (NOLOAD) : {
        __bss_start = .;
        *(.bss .bss.* .sbss .sbss.* COMMON)
        __bss_end = .;
    } > RAM
    .stack (NOLOAD) : {
        . += STACK_RESERVE;
        __stack_top = .;
    } > STACK
}
