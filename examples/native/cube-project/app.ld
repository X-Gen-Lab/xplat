ENTRY(Reset_Handler)
MEMORY {
    FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 512K
    RAM (rwx) : ORIGIN = 0x20000000, LENGTH = 80K
}
_estack = ORIGIN(RAM) + LENGTH(RAM);
PHDRS {
    rom PT_LOAD FLAGS(5);
    init PT_LOAD FLAGS(6);
}
SECTIONS {
    .isr_vector : { KEEP(*(.isr_vector)) } >FLASH :rom
    .text : { *(.text*) *(.rodata*) . = ALIGN(4); } >FLASH :rom
    .ARM.exidx : { *(.ARM.exidx*) } >FLASH :rom
    .preinit_array : {
        PROVIDE_HIDDEN(__preinit_array_start = .);
        KEEP(*(.preinit_array*))
        PROVIDE_HIDDEN(__preinit_array_end = .);
    } >FLASH :rom
    .init_array : {
        PROVIDE_HIDDEN(__init_array_start = .);
        KEEP(*(SORT(.init_array.*))) KEEP(*(.init_array))
        PROVIDE_HIDDEN(__init_array_end = .);
    } >FLASH :rom
    .data : ALIGN(4) { . = ALIGN(4); _sdata = .; *(.data*) . = ALIGN(4); _edata = .; } >RAM AT>FLASH :init
    _sidata = LOADADDR(.data);
    .bss (NOLOAD) : ALIGN(4) { . = ALIGN(4); _sbss = .; *(.bss*) *(COMMON) . = ALIGN(4); _ebss = .; } >RAM :NONE
    ASSERT(((_sidata | _sdata | _edata | _sbss | _ebss) % 4 == 0) && _ebss + 2048 <= _estack, "RAM budget: reserve 2 KiB MSP")
}
