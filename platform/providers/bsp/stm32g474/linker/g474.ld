ENTRY(Reset_Handler)
MEMORY {
    FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 512K
    RAM (rwx) : ORIGIN = 0x20000000, LENGTH = 16K
}
_stack_top = ORIGIN(RAM) + LENGTH(RAM);
PHDRS {
    rom PT_LOAD FLAGS(5);
    init PT_LOAD FLAGS(6);
}
SECTIONS {
    .vectors : { KEEP(*(.vectors)) } >FLASH :rom
    .text : { *(.text*) *(.rodata*) . = ALIGN(4); } >FLASH :rom
    .ARM.exidx : { *(.ARM.exidx*) } >FLASH :rom
    .data : ALIGN(4) { . = ALIGN(4); _sdata = .; *(.data*) . = ALIGN(4); _edata = .; } >RAM AT>FLASH :init
    _ldata = LOADADDR(.data);
    .bss (NOLOAD) : ALIGN(4) { . = ALIGN(4); _sbss = .; *(.bss*) *(COMMON) . = ALIGN(4); _ebss = .; } >RAM :NONE
    ASSERT(((_ldata | _sdata | _edata | _sbss | _ebss) % 4 == 0) && _ebss + 1024 <= _stack_top, "RAM budget: reserve 1 KiB MSP")
}
