"""Derive load, run, DMA and stack windows from a physical map and application partitions."""
from xplat_engine.model.hardware import erase_boundaries, integer, require
from xplat_engine.model.manifest import fields, identifier


def partition_layout(request, image, hardware, default_ram):
    fields(request, set(), "layout", {"partitions", "stack", "heap", "dma_bank", "dma_controller"})
    memory = hardware["memory"]
    flash = memory["flash"]
    aligned = erase_boundaries(flash)
    partitions = request.get("partitions", {image: {"offset": 0, "size": flash["size"]}})
    require(isinstance(partitions, dict) and image in partitions, f"missing partition for {image}")
    ranges = []
    for role, part in partitions.items():
        identifier(role, "partition")
        fields(part, {"offset", "size"}, role, {"reserved_prefix"})
        offset = integer(part["offset"], 0, flash["size"] - 1, "partition offset")
        size = integer(part["size"], 1, flash["size"] - offset, "partition size")
        require({offset, offset + size} <= aligned, f"{role}: partition splits a flash erase block")
        prefix = integer(part.get("reserved_prefix", 0), 0, size - 1, f"{role} reserved_prefix")
        require(prefix % 512 == 0, "reserved flash prefix must preserve vector alignment")
        ranges.append((offset, offset + size, role))
    ranges.sort()
    for left, right in zip(ranges, ranges[1:]):
        require(left[1] <= right[0], f"overlapping flash partitions: {left[2]} and {right[2]}")
    current = partitions[image]
    prefix = current.get("reserved_prefix", 0)
    origin = flash["origin"] + current["offset"] + prefix
    require(origin % 512 == 0, "misaligned Cortex-M vector base")
    stack = integer(request.get("stack", 2048), 256, 2**32, "stack")
    heap = integer(request.get("heap", 0), 0, 2**32, "heap")
    require((stack | heap) % 8 == 0, "stack and heap require 8-byte alignment")
    dma = request.get("dma_bank", default_ram)
    for name in (default_ram, dma):
        identifier(name, "RAM bank")
        require(name in memory and memory[name]["usage"] == "sram" and "alias_of" not in memory[name],
                f"expected a primary SRAM bank: {name}")
    for name in ("flash", default_ram, dma):
        require(memory[name].get("security", "shared") in ("shared", "nonsecure"),
                f"nonsecure Cortex image cannot access {name}")
    ram = memory[default_ram]
    require(stack + heap < ram["size"] and ram.get("executable"), "invalid RAM function, stack or heap placement")
    paths = memory[dma].get("dma", [])
    controller = request.get("dma_controller", paths[0] if paths else None)
    require(controller in paths, f"DMA controller {controller} cannot access {dma}")
    return dict(schema=1, partitions=partitions, origin=origin, size=current["size"] - prefix, ram=default_ram,
                stack=stack, heap=heap, dma_bank=dma, dma_controller=controller,
                alignment=hardware["core"]["capabilities"].get("cache_line_bytes", 4))


def staging_header(layout, flash_origin):
    """Expose a disjoint staging region only to a separately linked image."""
    part = layout["partitions"].get("staging")
    # An erase must never cover a protected prefix, even when the prefix
    # shares a block with image bytes. The raw staging API owns whole pages.
    if part is None or part.get("reserved_prefix", 0):
        return None
    if layout["origin"] == flash_origin + part["offset"]:
        return None
    return f"""#pragma once
#define XPLAT_STAGING_BASE {flash_origin + part['offset']}u
#define XPLAT_STAGING_BYTES {part['size']}u
#define XPLAT_ACTIVE_BASE {layout['origin']}u
#define XPLAT_ACTIVE_BYTES {layout['size']}u
"""


def linker_script(layout, memory):
    ram = memory[layout["ram"]]
    dma = memory[layout["dma_bank"]]
    stack = layout["stack"]
    top = ram["origin"] + ram["size"]
    align = layout["alignment"]
    other = dma is not ram
    extra = f'DMA (rw) : ORIGIN = {dma["origin"]}, LENGTH = {dma["size"]}' if other else ""
    return f"""ENTRY(Reset_Handler)
MEMORY {{
  FLASH (rx) : ORIGIN = {layout['origin']}, LENGTH = {layout['size']}
  RAM (rwx) : ORIGIN = {ram['origin']}, LENGTH = {ram['size'] - stack}
  STACK (rw) : ORIGIN = {top - stack}, LENGTH = {stack}
  {extra}
}}
PHDRS {{
  rom PT_LOAD FLAGS(5);
  init PT_LOAD;
}}
_estack = ORIGIN(STACK) + LENGTH(STACK);
SECTIONS {{
  .isr_vector : {{ KEEP(*(.isr_vector)) }} > FLASH :rom
  .text : {{ *(.text*) *(.rodata*) KEEP(*(.init)) KEEP(*(.fini)) . = ALIGN(4); }} > FLASH :rom
  .ARM.extab : {{ *(.ARM.extab*) }} > FLASH :rom
  .ARM.exidx : {{ __exidx_start = .; *(.ARM.exidx*) __exidx_end = .; }} > FLASH :rom
  .data : ALIGN(4) {{
    . = ALIGN(4); _sdata = .;
    PROVIDE_HIDDEN (__preinit_array_start = .); KEEP(*(.preinit_array*))
    PROVIDE_HIDDEN (__preinit_array_end = .);
    PROVIDE_HIDDEN (__init_array_start = .); KEEP(*(SORT_BY_INIT_PRIORITY(.init_array.*))) KEEP(*(.init_array))
    PROVIDE_HIDDEN (__init_array_end = .);
    *(.data*) *(.RamFunc*) *(.ramfunc*) . = ALIGN(4); _edata = .;
  }} > RAM AT> FLASH :init
  _sidata = LOADADDR(.data);
  .bss (NOLOAD) : ALIGN(4) {{ . = ALIGN(4); _sbss = .; *(.bss*) *(COMMON) . = ALIGN(4); _ebss = .; }} > RAM :NONE
  .noinit (NOLOAD) : {{ *(.noinit*) }} > RAM :NONE
  .dma (NOLOAD) : ALIGN({align}) {{ *(.dma*) . = ALIGN({align}); }} > {'DMA' if other else 'RAM'} :NONE
  .heap (NOLOAD) : ALIGN(8) {{ _end = .; . += {layout['heap']}; }} > RAM :NONE
  .stack (NOLOAD) : {{ . += LENGTH(STACK); }} > STACK :NONE
  ASSERT((_sidata | _sdata | _edata | _sbss | _ebss) % 4 == 0, "unaligned startup word transfer")
  ASSERT(ADDR(.isr_vector) == ORIGIN(FLASH), "vector base moved")
}}
"""
