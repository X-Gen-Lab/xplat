"""GNU single-image backend. All target-specific policy comes from the frozen IR."""
from fnmatch import fnmatchcase
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from xplat_engine.backends.inputs import check_symbol_dependencies, compiler_inputs
from xplat_engine.infrastructure.files import file_hash, require, sha
from xplat_engine.backends.gnu_driver import trace_driver
from xplat_engine.backends.gnu_cache import ObjectCache
from xplat_engine.infrastructure.tool_inputs import ToolFiles
from xplat_engine.infrastructure.toolchain import (
    allocated_elf_sections,
    fingerprint,
    freeze_preprocessed,
    object_symbols,
    system_includes,
)


def validate(plan):
    config = plan["build"]["config"]
    required = {"tools", "triple", "abi", "cflags", "ldflags", "libs", "runtime_files", "outputs", "memory_regions"}
    optional = {"newlib_headers", "tool_prefix_env", "tool_env", "bfd_offsets"}
    require(isinstance(config, dict) and required <= config.keys() <= required | optional,
            "incomplete or unknown GNU configuration fields")
    tools = config["tools"]
    require(isinstance(tools, dict) and {"gcc", "objdump"} <= tools.keys() <= {"gcc", "objdump", "objcopy"},
            "GNU backend needs gcc and objdump tools")
    require(all(isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_.+-]+", v) and not v.startswith("-")
                for v in tools.values()), "GNU tool must name an installed executable")
    require(isinstance(config["triple"], str) and re.fullmatch(r"[a-zA-Z0-9_*.-]+", config["triple"]),
            "invalid compiler triple")
    patterns = {
        "abi": r"-m[a-zA-Z0-9_+.-]+(?:=[a-zA-Z0-9_+.-]+)?",
        "cflags": r"(?:-D[A-Za-z_]\w*(?:=[A-Za-z_0-9.+-]+)?|-std=(?:gnu|c)(?:89|99|11|17)|-ffreestanding)",
        "ldflags": r"-(?:nostdlib|nostartfiles|nodefaultlibs|no-pie|static)",
        "libs": r"[A-Za-z0-9_+-]+",
        "runtime_files": r"[A-Za-z0-9_+.-]+(?:/[A-Za-z0-9_+.-]+)*",
    }
    for key, pattern in patterns.items():
        require(isinstance(config[key], list) and all(isinstance(v, str) and re.fullmatch(pattern, v)
                and ".." not in Path(v).parts for v in config[key]), f"invalid GNU {key}")
    rename = config.get("tool_env", {})
    envs = ["CROSS"] if "tool_prefix_env" not in config else [config["tool_prefix_env"]]
    require(isinstance(rename, dict) and rename.keys() <= tools.keys(), "invalid GNU tool override")
    require(all(isinstance(v, str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", v)
                for v in [*envs, *rename.values()]), "invalid GNU tool environment variable")
    require(type(config.get("newlib_headers", False)) is bool, "invalid GNU newlib_headers")
    outputs = config["outputs"]
    require(isinstance(outputs, dict) and (not outputs or "objcopy" in tools), "missing GNU objcopy")
    for name, switches in outputs.items():
        require(name in {"app.hex", "app.bin"} and isinstance(switches, list) and
                len(switches) in {2, 4} and switches[:2] == ["-O", {"app.hex": "ihex", "app.bin": "binary"}[name]]
                and (len(switches) == 2 or switches[2] == "-R" and isinstance(switches[3], str)
                     and re.fullmatch(r"\.[a-zA-Z0-9_.]+", switches[3])), f"invalid GNU output {name}")
    regions = config["memory_regions"]
    require(isinstance(regions, dict) and (not regions or {"flash", "ram"} <= regions.keys() <=
            {"flash", "ram", "stack"}) and
            all(isinstance(names, list) and names and all(isinstance(s, str) and s for s in names)
                for names in regions.values()), "invalid GNU memory region roles")
    physical_ranges(plan)


def probe(plan, env):
    validate(plan)
    config = plan["build"]["config"]
    tools = {}
    for role, default in config["tools"].items():
        override = os.environ.get(config.get("tool_env", {}).get(role, ""))
        prefix = os.environ.get(config.get("tool_prefix_env", ""))
        name = override or (prefix + role if prefix is not None else default)
        found = shutil.which(name, path=env["PATH"])
        require(found, f"missing {role} executable: {name}")
        tools[role] = Path(found).resolve()

    gcc = tools["gcc"]
    nm_name = subprocess.check_output([gcc, "-print-prog-name=nm"], text=True, env=env).strip()
    nm = shutil.which(nm_name, path=env["PATH"])
    require(nm, "missing GNU compiler helper: nm")
    tools["nm"] = Path(nm).resolve()
    triple = subprocess.check_output([gcc, "-dumpmachine"], text=True, env=env).strip()
    require(fnmatchcase(triple, config["triple"]), f"compiler target mismatch for {plan['target']}: {triple}")
    observed = ToolFiles(env)
    records = fingerprint(dict(tools, python=Path(sys.executable)), env)
    records["host_runtime"] = {role: observed.program(path) for role, path in tools.items()}
    records["host_runtime"]["python"] = observed.program(Path(sys.executable))
    for role in ("cc1", "as", "ld", "collect2"):
        name = subprocess.check_output([gcc, "-print-prog-name=" + role], text=True, env=env).strip()
        records["host_runtime"][role] = observed.program(observed.executable(name))
    tools["observed"] = observed
    records["compiler_target"] = triple
    records["compiler_abi"] = compiler_abi(gcc, config["abi"], plan.get("abi", {}), env)
    records["gcc_specs_sha256"] = sha(subprocess.check_output([gcc, "-dumpspecs"], env=env))
    records["runtime_files"] = {}
    runtime_paths = {}
    for lib in config["runtime_files"]:
        path = Path(subprocess.check_output([gcc, *config["abi"], "-print-file-name=" + lib],
                                            text=True, env=env).strip())
        require(path.is_absolute() and path.is_file(), f"missing compiler runtime input: {lib}")
        runtime_paths[path.resolve()] = records["runtime_files"][lib] = observed.digest(path)
    # The driver adds CRT files/libraries, and lib*.so can itself be a linker
    # script. Probe the configured toolchain defaults even on older AVR BFD
    # releases which have no --dependency-file.
    with tempfile.TemporaryDirectory(prefix="xplat-gnu-link-") as folder:
        work = Path(folder)
        subprocess.run([gcc, *config["abi"], "-x", "c", "-c", "-", "-o", "probe.o"],
                       cwd=work, input=b"int main(void) { return 0; }\n", env=env, check=True)
        inputs = link_inputs(gcc, config, work, ["probe.o"], ["-Wl,-e,main"], "probe.elf", env)
        for path in sorted(inputs - {work / "probe.o"}):
            if path not in runtime_paths:
                digest = runtime_paths[path] = observed.digest(path)
                records["runtime_files"][f"implicit/{digest}/{path.name}"] = digest
    tools["linker_inputs"] = runtime_paths
    return tools, records


def link_command(gcc, config, objects, link_flags, output, *, trace_collect2=False):
    diagnostics = "-Wl,-v,--gc-sections,--verbose" if trace_collect2 else "-Wl,--gc-sections,--verbose"
    return [gcc, *config["abi"], *config["ldflags"], "-save-temps=obj", *link_flags, *objects,
            diagnostics, *["-l" + name for name in config["libs"]], "-o", output]


def link_inputs(gcc, config, work, objects, link_flags, output, env, *, observed=None, expected=None):
    args = link_command(gcc, config, objects, link_flags, output, trace_collect2=observed is not None)
    if observed is None:
        trace = subprocess.check_output(args, cwd=work, env=env, text=True)
    else:
        actual, trace = trace_driver(args, work, env, observed, [("collect2", "ld")], execute=True)
        require(actual == expected, "GNU linker driver command changed after configure")
    opened = re.findall(r"^(?:opened script file (.+)|attempt to open (.+) succeeded)$", trace, re.M)
    inputs = {(work / (script or binary)).resolve() for script, binary in opened}
    require(all((work / name).resolve() in inputs for name in objects), "missing GNU linker input trace")
    return inputs


def compiler_abi(gcc, flags, declared, env):
    # Query the compiler in the selected machine mode, independent of application macros.
    query = "__CHAR_BIT__ __BYTE_ORDER__ __ORDER_LITTLE_ENDIAN__ __ORDER_BIG_ENDIAN__ __SIZEOF_POINTER__\n"
    words = subprocess.check_output([gcc, *flags, "-E", "-P", "-x", "c", "-"], input=query,
                                    text=True, env=env).split()
    require(len(words) == 5 and all(word.isdecimal() for word in words),
            "GNU compiler cannot report its C byte size, byte order and pointer width")
    bits, order, little, big, pointer_bytes = map(int, words)
    require(little != big and order in (little, big), "unsupported GNU compiler byte order")
    actual = {"c_byte_bits": bits, "endianness": "little" if order == little else "big",
              "generic_pointer_bits": pointer_bytes * bits}
    for key, value in actual.items():
        if key in declared and not (key == "endianness" and declared[key] == "compiler-defined"):
            require(type(declared[key]) is type(value) and declared[key] == value,
                    f"GNU ABI {key}: declared {declared[key]!r}, compiler provides {value!r}")
    return actual


def dependency_names(file):
    body = file.read_text().replace("\\\n", " ").partition(":")[2]
    # GCC quotes spaces and hashes for Make and spells a literal dollar as $$.
    return [re.sub(r"\\([\s#])", r"\1", token).replace("$$", "$")
            for token in re.findall(r"(?:\\.|[^\s\\])+", body)]


def unit_options(source, flags, index, abi):
    """Use the same language, intermediate and driver phases at freeze and execution."""
    suffix = Path(source).suffix
    if suffix == ".s":
        return list(abi), source, [("as",)]
    if suffix in {".cpp", ".cc", ".cxx"}:
        cpp = [flag for flag in flags if not flag.startswith("-std=")]
        return [*cpp, "-std=c++17", "-fno-exceptions", "-fno-rtti"], f"obj/{index}.ii", [("cc1plus",), ("as",)]
    require(suffix == ".c", f"unsupported GNU translation unit: {source}")
    return flags, f"obj/{index}.i", [("cc1",), ("as",)]


def compile_command(gcc, flags, index, intermediate):
    return [gcc, *flags, "-save-temps=obj", f"-Wa,--MD,obj/{index}.as.d", "-c", intermediate, "-o", f"obj/{index}.o"]


def board_link_flags(plan):
    linker = plan["build"]["files"].get("linker")
    flags = ["-Wl,-Map,image/link.map"]
    if linker is not None:
        flags.extend(["-L" + str(Path(linker).parent), "-T" + linker])
    if "layout" in plan["build"]:
        flags.append("-Wl,--wrap=SystemInit,--wrap=main")
    return flags


def prepare(plan, stage, tools, env):
    config = plan["build"]["config"]
    gcc = tools["gcc"]
    sources = plan["sources"]
    flags = [*config["abi"], "-std=c99", "-Os", "-ffunction-sections", "-fdata-sections", *config["cflags"]]
    if config.get("newlib_headers"):
        newlib = gcc.parent.parent / "include/newlib"
        if newlib.is_dir():
            flags += ["-isystem", str(newlib)]
    system = system_includes(gcc, flags, env, stage)
    public = plan["include_dirs"]
    includes = ["-I" + name for name in public]
    allowed = compiler_inputs(plan, stage)
    (stage / "obj").mkdir()
    headers = {}
    options = subprocess.check_output([gcc, *flags, "-Q", "--help=target", "--help=optimizers", "--help=common", "--help=c",
                                       "-S", "-x", "c", os.devnull, "-o", os.devnull], env=env, cwd=stage)
    headers["decisions/gnu-options"] = sha(options)
    macros = subprocess.check_output([gcc, *flags, "-dM", "-E", "-x", "c", "-"],
                                     input=b"", env=env, cwd=stage)
    headers["decisions/gnu-macros"] = sha(b"\n".join(sorted(macros.splitlines())))
    systems = {"c": system}
    for index, source in enumerate(sources):
        options, intermediate, phases = unit_options(source, flags, index, config["abi"])
        if not source.endswith(".s"):
            (stage / intermediate).touch()
        command = compile_command(gcc, options, index, intermediate)
        decision, _ = trace_driver(command, stage, env, tools["observed"], phases)
        headers["driver/" + source] = decision
        if source.endswith(".s"):
            headers["translation/" + source] = file_hash(stage / source)
            continue
        language = "c++" if intermediate.endswith(".ii") else "c"
        if language not in systems:
            systems[language] = system_includes(gcc, options, env, stage, language=language)
        system = systems[language]
        dep = Path("obj") / f"{index}.d"
        argv = [gcc, *options, *includes, "-E", "-fno-canonical-system-headers", "-MD", "-MT", "unit", "-MF", dep,
                source, "-o", intermediate]
        subprocess.run(argv, cwd=stage, env=env, check=True)
        for name in dependency_names(stage / dep):
            # Keep the system-exported spelling for sysroots that symlink individual headers.
            exported = Path(os.path.abspath(stage / name))
            path = exported.resolve()
            if path in allowed[source]:
                continue
            for number, base in enumerate(system):
                if exported.is_relative_to(base):
                    key = f"system/{language}/{number}/{exported.relative_to(base).as_posix()}"
                    if key not in headers:
                        headers[key] = file_hash(path)
                    break
            else:
                raise ValueError(f"undeclared compiler input: {name} for {source}; check module dependencies")
        headers["translation/" + source] = freeze_preprocessed(stage / intermediate, system)
    objects = [f"obj/{index}.o" for index in range(len(sources))]
    # Older GCC drivers check that linker arguments exist even in print-only mode.
    for obj in objects:
        (stage / obj).touch()
    command = link_command(gcc, config, objects, board_link_flags(plan), "image/app.elf", trace_collect2=True)
    headers["decisions/gnu-link"], _ = trace_driver(command, stage, env, tools["observed"], [("collect2", "ld")])
    return (flags, headers), headers


def build(plan, stage, prepared, tools, env):
    gcc = tools["gcc"]
    config = plan["build"]["config"]
    flags, decisions = prepared
    output = stage / "image"
    output.mkdir()
    objects = {}
    support = {stage / key for key in plan["build"]["files"].values()}
    cache = ObjectCache(plan, stage, decisions, tools["cache_identity"]) if "cache_identity" in tools else None
    for index, source in enumerate(plan["sources"]):
        obj = f"obj/{index}.o"
        dep = f"obj/{index}.as.d"
        options, intermediate, phases = unit_options(source, flags, index, plan["build"]["config"]["abi"])
        require(file_hash(stage / intermediate) == decisions["translation/" + source],
                f"GNU preprocessed input changed: {source}")
        command = compile_command(gcc, options, index, intermediate)
        if cache and cache.restore(source, stage / obj):
            objects[obj] = source
            continue
        actual, _ = trace_driver(command, stage, env, tools["observed"], phases, execute=True)
        require(actual == decisions["driver/" + source], f"GNU compiler driver command changed for {source}")
        assembly = source if source.endswith(".s") else f"obj/{index}.s"
        names = dependency_names(stage / dep)
        require(assembly in names, f"missing GNU assembler input trace for {source}")
        for name in names:
            # GAS also records the compiler's .file directive as a dependency.
            if name in (assembly, Path(source).name):
                continue
            require((stage / name).resolve() in support, f"undeclared GNU assembler input: {name}")
        if cache:
            cache.remember(source, stage / obj)
        objects[obj] = source
    check_symbol_dependencies(plan, object_symbols(tools["nm"], objects, stage, env))
    if cache:
        cache.check(objects, stage)
    used = link_inputs(gcc, config, stage, objects, board_link_flags(plan), "image/app.elf", env,
                       observed=tools["observed"], expected=decisions["decisions/gnu-link"])
    staged = {stage / name for name in (*objects, *plan["build"]["files"].values())}
    for path in used - staged:
        require(path in tools["linker_inputs"], f"undeclared GNU linker input: {path}")
        require(file_hash(path) == tools["linker_inputs"][path], f"GNU linker input changed: {path}")
    for filename, switches in config["outputs"].items():
        subprocess.run([tools["objcopy"], *switches, "app.elf", filename], cwd=output, env=env, check=True)
    verify_inputs(plan, stage, prepared, tools, env)
    return output


def verify_inputs(plan, stage, prepared, tools, env):
    flags, decisions = prepared
    for index, source in enumerate(plan["sources"]):
        options, intermediate, phases = unit_options(source, flags, index, plan["build"]["config"]["abi"])
        require(file_hash(stage / intermediate) == decisions["translation/" + source],
                f"GNU preprocessed input changed: {source}")
    tools["observed"].verify()


def physical_windows(plan):
    """Translate each bus window to BFD coordinates and identify its backing store."""
    memory = plan.get("hardware", {}).get("memory", {})
    spaces = {bank["space"] for bank in memory.values()}
    offsets = plan["build"]["config"].get("bfd_offsets")
    if offsets is None:
        require(len(spaces) <= 1, "GNU BFD offsets required for disjoint hardware address spaces")
        offsets = dict.fromkeys(spaces, 0)
    require(isinstance(offsets, dict) and
            all(isinstance(name, str) and type(value) is int and -(2**64) < value < 2**64
                for name, value in offsets.items()), "invalid GNU BFD offsets")
    require(spaces <= offsets.keys(), f"missing GNU BFD offsets for {sorted(spaces - offsets.keys())}")
    declared = plan.get("hardware", {}).get("architecture", {}).get("address_spaces")
    if declared is not None:
        require(offsets.keys() <= set(declared), "GNU BFD offsets name an unknown hardware address space")
    windows = []
    for name, bank in memory.items():
        start = bank["origin"] + offsets[bank["space"]]
        end = start + bank["size"]
        require(0 <= start < end <= 2**64, f"GNU BFD address outside representable range for {name}")
        windows.append((start, end, bank["space"], bank.get("usage", "other"), name, bank.get("alias_of", name)))
    windows.sort(key=lambda window: window[0])
    for left, right in zip(windows, windows[1:]):
        require(left[1] <= right[0], "overlapping hardware banks in GNU BFD address space")
    return windows


def contiguous_ranges(windows):
    intervals = []
    for start, end, space, usage, _, _ in windows:
        if intervals and intervals[-1][1:] == (start, space, usage):
            intervals[-1] = (intervals[-1][0], end, space, usage)
        else:
            intervals.append((start, end, space, usage))
    return [(start, end) for start, end, _, _ in intervals]


def physical_ranges(plan):
    return contiguous_ranges(physical_windows(plan))


def check_physical(ranges, name, kind, address, size):
    for index, (start, end) in enumerate(ranges):
        if start <= address and address + size <= end:
            return index
    raise ValueError(f"ELF section {name} {kind} [0x{address:x},0x{address + size:x}) outside physical memory")


def linker_regions(map_file, groups):
    """Collect named accounting intervals, counting exact aliases of a role once."""
    if not groups:
        return []
    content = map_file.read_text().partition("Memory Configuration")[2].partition("Linker script and memory map")[0]
    entries = {name: (int(origin, 16), int(length, 16)) for name, origin, length in re.findall(
        r"^\s*(\S+)\s+(0x[0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+)(?:[ \t]+[^\n]*)?$", content, re.M)}
    regions = set()
    for role, names in groups.items():
        require(all(name in entries for name in names), f"linker map missing {role} region from {names}")
        for name in names:
            origin, length = entries[name]
            require(length > 0 and origin + length <= 2**64, f"invalid linker region {name}")
            regions.add((origin, origin + length, role))
    ordered = sorted(regions)
    for left, right in zip(ordered, ordered[1:]):
        require(left[1] <= right[0], "overlapping linker accounting regions or conflicting roles")
    return ordered


def union_size(spans):
    used = 0
    previous_end = 0
    for start, end in sorted(spans):
        used += max(0, end - max(start, previous_end))
        previous_end = max(end, previous_end)
    return used


def inspect(plan, image, tools, env):
    config = plan["build"]["config"]
    regions = linker_regions(image / "link.map", config["memory_regions"])
    windows = physical_windows(plan)
    physical = contiguous_ranges(windows)
    # Each range contributes its occupied high-water mark, including alignment
    # from its own origin. Keep physical banks distinct when no linker roles exist.
    roles = {"sram": "ram", "flash": "flash", "other": "other"}
    role_usage = {"ram": "sram", "stack": "sram", "flash": "flash", "other": "other"}
    if not regions:
        regions = [(start, end, roles[usage]) for start, end, _, usage, _, _ in windows if usage in roles]
    else:
        regions += [(start, end, "other") for start, end, _, usage, _, _ in windows if usage == "other"]
    high_water = {region: region[0] for region in regions}
    occupied = {}
    sections = []
    totals = {"load_bytes": 0}
    process = not windows and not regions and plan.get("domain") == "posix"
    if process:
        totals["static_ram_bytes"] = 0
    elif not windows:
        totals["physical_bank_accounting"] = "unresolved: no hardware memory map"
    for section in allocated_elf_sections(tools["objdump"], image / "app.elf", env):
        sections.append(section)
        name, size, vma, lma = (section[key] for key in ("name", "size", "vma", "lma"))
        flags = section["flags"]
        loaded = "LOAD" in flags
        if loaded:
            totals["load_bytes"] += size
        if process:
            # A process image has permissions but no physical bank inventory.
            section["category"] = "process-readonly" if "READONLY" in flags else "process-writable"
            if "READONLY" not in flags:
                totals["static_ram_bytes"] += size
            continue
        section["category"] = "loaded" if loaded else "zero-fill-or-reservation"
        if not windows and not regions:
            continue
        for kind, address in (("VMA", vma), ("LMA", lma)):
            if kind == "LMA" and (not loaded or vma == lma):
                continue
            end = address + size
            if physical:
                check_physical(physical, name, kind, address, size)
            covering = [w for w in windows if address < w[1] and end > w[0]]
            # With linker roles alone use BFD addresses as the only observable coordinates.
            for base, limit, space, usage, window, bank in covering or [(0, 2**64, "bfd", None, None, "bfd")]:
                low, high = max(address, base), min(end, limit)
                matches = [r for r in regions if r[0] <= low and high <= r[1]
                           and (usage is None or role_usage[r[2]] == usage)]
                require(len(matches) == 1, f"ELF section {name} {kind} has no covering accounting region")
                region, = matches
                high_water[region] = max(high_water[region], high)
                role = region[2]
                require(kind != "VMA" or role != "flash" or "READONLY" in flags or not windows,
                        f"ELF section {name} has a writable VMA in read-only physical flash")
                require(role != "stack" or (name == ".stack" and not loaded),
                        f"ELF section {name} conflicts with the reserved stack")
                # Coordinates relative to one backing store also identify mirrored addresses.
                start_offset, end_offset = low - base, high - base
                source_offset = low - address
                for old_start, old_end, owner, _, old_kind, old_offset in occupied.get(bank, []):
                    same = (owner is section and kind != old_kind and source_offset == old_offset and
                            (start_offset, end_offset) == (old_start, old_end))
                    require(same or end_offset <= old_start or old_end <= start_offset,
                            f"ELF sections {owner['name']} and {name} overlap in physical bank {bank}")
                occupied.setdefault(bank, []).append((start_offset, end_offset, section, role, kind, source_offset))
                purpose = "VMA+LMA" if loaded and vma == lma else kind
                section["placements"].append(dict(kind=purpose, address=low, size=high - low, space=space,
                                                  window=window, bank=bank, offset=start_offset, role=role))
    require(sections, "could not inspect allocated ELF sections")
    accounting = []
    charges = []
    if regions:
        by_bank = {}
        for (start, _, role), high in sorted(high_water.items()):
            if high == start:
                continue
            accounting.append(dict(role=role, origin=start, end=high, extent_bytes=high - start))
            if not windows:
                by_bank.setdefault((role, "bfd"), []).append((start, high))
            for base, limit, _, usage, _, bank in windows:
                left, right = max(base, start), min(limit, high)
                if left < right and role_usage[role] == usage:
                    by_bank.setdefault((role, bank), []).append((left - base, right - base))
        for (role, bank), spans in sorted(by_bank.items()):
            extent = union_size(spans)
            allocated = union_size((lo, hi) for lo, hi, _, kind, _, _ in occupied.get(bank, ()) if kind == role)
            charges.append(dict(bank=bank, role=role, charged_bytes=extent, allocated_bytes=allocated,
                                padding_bytes=extent - allocated))
        if windows:
            unresolved = []
            for role, field in (("ram", "static_ram_bytes"), ("flash", "flash_bytes"),
                                ("stack", "stack_reservation_bytes")):
                accounting_windows = [(start, end) for start, end, kind in regions if kind == role]
                if any(role_usage[role] == usage and start < limit and origin < end
                       for origin, limit, _, usage, _, _ in windows for start, end in accounting_windows):
                    totals[field] = sum(bank["charged_bytes"] for bank in charges if bank["role"] == role)
                elif accounting_windows:
                    unresolved.append(role)
            if unresolved:
                totals["physical_bank_accounting"] = "unresolved: no authoritative " + ", ".join(unresolved) + " window"
    symbols = subprocess.check_output([tools["objdump"], "-t", "app.elf"], cwd=image, env=env, text=True)
    heap = {"malloc", "calloc", "realloc", "free", "aligned_alloc", "pvPortMalloc", "vPortFree",
            "_malloc_r", "_calloc_r", "_realloc_r", "_free_r", "__brkval", "__flp"}
    linked = set()
    for line in symbols.splitlines():
        if line.split() and re.match(r"^[0-9a-fA-F]+\s", line):
            symbol = line.split()[-1].split("@")[0].removeprefix("__wrap_")
            if symbol in heap:
                linked.add(symbol)
    if "layout" in plan["build"]:
        from xplat_engine.backends.cortex_image import check_image
        totals.update(check_image(plan, image, sections, symbols, tools, env))
    return {"stack_reservation_bytes": None, **totals,
            "sections": sections, "accounting_ranges": accounting, "bank_charges": charges,
            "heap_symbols": sorted(linked), "heap_reservation_bytes": totals.get("heap_reservation_bytes"),
            "stack_peak_bytes": None, "heap_peak_bytes": None}
