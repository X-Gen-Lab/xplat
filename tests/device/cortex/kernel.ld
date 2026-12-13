/* CPU-only QEMU harness. Cortex-M33 starts in the secure alias on AN505. */
MEMORY {
    ROM (rx)  : ORIGIN = rom_base, LENGTH = 128K
    RAM (rwx) : ORIGIN = ram_base, LENGTH = 16K
}
ENTRY(reset)
SECTIONS {
    .vectors : { KEEP(*(.vectors)) } > ROM
    .text : { *(.text*) *(.rodata*) } > ROM
    .data : { *(.data*) } > RAM
    .bss (NOLOAD) : { *(.bss*) *(COMMON) } > RAM
    stack = ORIGIN(RAM) + LENGTH(RAM);
    ASSERT(. <= stack - 2048, "main stack exhausted")
}
