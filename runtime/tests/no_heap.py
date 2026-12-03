"""Check the final ATmega ELF symbol table for heap routines and unresolved symbols."""
import subprocess
import sys

tool, elf = sys.argv[1:]
symbols = subprocess.check_output([tool, "-P", elf], text=True)
forbidden = {"malloc", "calloc", "realloc", "free", "__brkval", "__flp"}
for line in symbols.splitlines():
    symbol, kind, *_ = line.split()
    if symbol.removeprefix("__wrap_") in forbidden or kind == "U":
        raise SystemExit(f"unexpected AVR symbol: {line}")
print("PASS AVR ELF contains no malloc/calloc/realloc/free, avr-libc heap state, or undefined symbols")
