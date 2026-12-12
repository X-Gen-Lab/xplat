"""Build Intel HEX from the frozen MCS-51 plan with SDCC's small memory model."""
import itertools
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile

from xplat_engine.backends.inputs import check_symbol_dependencies, compiler_inputs as source_inputs
from xplat_engine.infrastructure.files import file_hash, require, sha
from xplat_engine.infrastructure.tool_inputs import ToolFiles
from xplat_engine.infrastructure.toolchain import freeze_preprocessed

LIBRARIES = ("mcs51", "libsdcc", "libint", "liblong", "libfloat")
TARGET_MODE = ("-mmcs51", "--model-small")


def run_driver(sdcc, arguments, work, env, observed, helpers):
    """Run SDCC and verify the subprocesses it actually invoked."""
    output = subprocess.check_output([sdcc, "-V", *arguments], cwd=work, env=env, text=True)
    programs, data = [], []
    for line in output.splitlines():
        if line.startswith("+ "):
            words = shlex.split(line[2:])
            require(words, "malformed SDCC driver trace")
            location = Path(words[0])
            if os.path.dirname(words[0]):
                location = work / location
            programs.append(observed.executable(location))
        else:
            data.append(line)
    require(programs == list(helpers), "SDCC driver selected unexpected helper programs")
    observed.verify()
    return "\n".join(data)


def layout_flags(plan):
    config = plan["build"]["config"]
    unknown = set(config) - {"model", "memory"}
    if unknown:
        raise ValueError(f"unknown SDCC config keys: {', '.join(sorted(unknown))}")
    if config.get("model") != "small":
        raise ValueError("SDCC MCS-51 requires the small memory model")
    selected = config.get("memory")
    if not isinstance(selected, dict) or set(selected) != {"code", "iram", "xram"}:
        raise ValueError("SDCC requires code, iram and xram region names")
    regions = plan.get("hardware", {}).get("memory", {})
    flags = []
    for role, space, maximum, origin_flag, size_flag in (
        ("code", "code", 65536, "--code-loc", "--code-size"),
        ("iram", "idata", 256, None, "--iram-size"),
        ("xram", "xdata", 65536, "--xram-loc", "--xram-size"),
    ):
        name = selected[role]
        region = regions.get(name) if isinstance(name, str) else None
        if not isinstance(region, dict) or region.get("space") != space:
            raise ValueError(f"SDCC {role} needs a {space} region, got {name!r}")
        if "alias_of" in region:
            raise ValueError(f"SDCC cannot account an aliased {role} selection: {name}")
        origin, size = region.get("origin"), region.get("size")
        if (type(origin) is not int or type(size) is not int or origin < 0 or size <= 0
                or origin + size > maximum or (origin_flag is None and origin != 0)):
            raise ValueError(f"SDCC {role} region {name} has invalid origin or size")
        if origin_flag:
            flags.extend([origin_flag, str(origin)])
        flags.extend([size_flag, str(size)])
    return flags


def search_paths(sdcc, env):
    output = subprocess.check_output([sdcc, *TARGET_MODE, "--print-search-dirs"],
                                     text=True, env=env)
    groups = {}
    key = None
    for line in output.splitlines():
        if line.endswith(":"):
            key = line[:-1]
            groups[key] = []
        elif key and line.strip():
            path = Path(line.strip()).resolve()
            if path.is_dir() and path not in groups[key]:
                groups[key].append(path)
    return groups


def compiler_abi(sdcc, env, observed, helpers):
    """Read ABI constants from an image generated with the production compiler mode."""
    source = """#include <limits.h>
#if !defined(__SDCC_mcs51) || !defined(__SDCC_MODEL_SMALL)
#error expected the MCS-51 small model
#endif
const __code __at(0x0200) unsigned char widths[] = {
    CHAR_BIT, CHAR_BIT * sizeof(char *), CHAR_BIT * sizeof(__code char *),
    CHAR_BIT * sizeof(__data char *), CHAR_BIT * sizeof(__idata char *),
    CHAR_BIT * sizeof(__xdata char *)
};
const __code __at(0x0210) unsigned short order = 0x0102;
void main(void) {}
"""
    with tempfile.TemporaryDirectory(prefix="xplat-sdcc-abi-") as temp:
        work = Path(temp)
        (work / "abi.c").write_text(source, encoding="ascii")
        run_driver(sdcc, [*TARGET_MODE, "--std-c99", "--out-fmt-ihx", "-o", "abi.ihx", "abi.c"],
                   work, env, observed, (helpers["sdcpp"], helpers["sdas8051"], helpers["sdld"]))
        image = ihex_image(work / "abi.ihx")
    widths = ("c_byte_bits", "generic_pointer_bits", "code_pointer_bits", "data_pointer_bits",
              "idata_pointer_bits", "xdata_pointer_bits")
    try:
        actual = {name: image[0x200 + offset] for offset, name in enumerate(widths)}
        actual["endianness"] = {(2, 1): "little", (1, 2): "big"}[(image[0x210], image[0x211])]
    except KeyError as error:
        raise ValueError("missing or unsupported representation in the SDCC ABI probe") from error
    actual.update(memory_model="mcs51.small", architecture_id="mcs51",
                  address_spaces=["code", "data", "idata", "xdata"])
    return actual


def validate_abi(plan, actual):
    hardware = plan["hardware"]
    # Architecture and core capabilities are authored by their hardware packages.
    # All other ABI claims need an implementation in this compiler backend.
    supported = {"core_id", "soc_id", "board_id"}
    for layer in ("architecture", "core"):
        supported.update(hardware[layer].get("capabilities", {}))
    for key, value in plan["abi"].items():
        if key in actual:
            expected = actual[key]
            if key == "address_spaces":
                valid = isinstance(value, list) and all(item in expected for item in value)
            else:
                valid = type(value) is type(expected) and value == expected
            if not valid:
                raise ValueError(f"SDCC ABI {key}: declared {value!r}, compiler provides {expected!r}")
        elif key not in supported:
            raise ValueError(f"unsupported SDCC ABI property: {key}")


def probe(plan, env):
    layout_flags(plan)
    compiler = shutil.which("sdcc", path=env["PATH"])
    if not compiler:
        raise ValueError("missing SDCC compiler: sdcc")
    sdcc = Path(compiler).resolve()
    version = subprocess.check_output([sdcc, "--version"], text=True, env=env).splitlines()[0]
    if "mcs51" not in version:
        raise ValueError("SDCC compiler has no MCS-51 port")
    groups = search_paths(sdcc, env)
    helpers = {"sdcc": sdcc}
    for name in ("sdcpp", "sdas8051", "sdld"):
        helper = next((path / name for path in groups.get("programs", []) if (path / name).is_file()), None)
        if not helper:
            helper = shutil.which(name, path=env["PATH"])
        if not helper:
            raise ValueError(f"missing SDCC helper: {name}")
        helpers[name] = Path(helper).resolve()
    # Some SDCC distributions ship a separate GCC preprocessor executable.
    cc1 = subprocess.run([helpers["sdcpp"], "-print-prog-name=cc1"], stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, env=env)
    if cc1.returncode == 0:
        candidate = Path(cc1.stdout.strip())
        if candidate.name == "cc1" and candidate.is_file():
            helpers["cc1"] = candidate.resolve()
    libraries = {}
    for name in LIBRARIES:
        filename = name + ".lib"
        path = next((folder / filename for folder in groups.get("libdir", []) if (folder / filename).is_file()), None)
        if path is None:
            raise ValueError(f"missing SDCC small-model runtime: {filename}")
        libraries[filename] = path
    observed = ToolFiles(env)
    selected = {name: observed.program(path) for name, path in helpers.items()}
    records = {"version": version, "helpers": {k: value["sha256"] for k, value in selected.items()},
               "host_runtime": {k: value["runtime"] for k, value in selected.items()},
               "libraries": {k: observed.digest(p) for k, p in libraries.items()}}
    records["abi"] = compiler_abi(sdcc, env, observed, helpers)
    validate_abi(plan, records["abi"])
    return {"sdcc": sdcc, "helpers": helpers, "observed": observed, "include": groups.get("includedir", []),
            "libraries": libraries, "library_hashes": records["libraries"]}, records


def prepare(plan, stage, tools, env):
    flags = [*TARGET_MODE, "--std-c99", "--opt-code-size", *["-I" + key for key in plan["include_dirs"]]]
    observed = tools["observed"]
    preprocessor = (tools["helpers"]["sdcpp"],)
    allowed = source_inputs(plan, stage)
    compiler_inputs = {}
    (stage / "objects-sdcc").mkdir()
    prepared = []
    for index, source in enumerate(plan["sources"]):
        dep = run_driver(tools["sdcc"], [*flags, "-M", source], stage, env, observed, preprocessor)
        _, separator, names = dep.replace("\\\n", " ").partition(":")
        if not separator:
            raise ValueError(f"SDCC produced no dependency list for {source}")
        for item in re.findall(r"(?:\\.|[^\s\\])+", names):
            name = re.sub(r"\\([\s#])", r"\1", item).replace("$$", "$")
            path = (stage / name).resolve()
            if path in allowed[source]:
                continue
            for number, root in enumerate(tools["include"]):
                if path.is_relative_to(root):
                    compiler_inputs[f"system/{number}/{path.relative_to(root).as_posix()}"] = observed.digest(path)
                    break
            else:
                raise ValueError(f"undeclared SDCC compiler input: {name} for {source}; check module dependencies")
        output = Path("objects-sdcc") / f"unit{index}.i"
        run_driver(tools["sdcc"], [*flags, "-E", source, "-o", output], stage, env, observed, preprocessor)
        digest = freeze_preprocessed(stage / output, tools["include"])
        compiler_inputs["translation/" + source] = digest
        prepared.append((output, digest))
    # Give the linker relocatable, locked library paths. Its map then names
    # identical inputs in different SDK installations and checkout locations.
    libdir = stage / "sdcc-lib"
    libdir.mkdir()
    for name, path in tools["libraries"].items():
        data = path.read_bytes()
        if sha(data) != tools["library_hashes"][name]:
            raise ValueError(f"SDCC runtime changed during configuration: {name}")
        (libdir / name).write_bytes(data)
    return prepared, compiler_inputs


def build(plan, stage, prepared, tools, env):
    objects = []
    symbols = []
    for key, (source, digest) in zip(plan["sources"], prepared):
        assembly, obj = source.with_suffix(".asm"), source.with_suffix(".rel")
        preprocessed = (stage / source).read_bytes()
        require(sha(preprocessed) == digest, f"SDCC preprocessed input changed: {key}")
        subprocess.run([tools["sdcc"], "--c1mode", *TARGET_MODE, "--std-c99",
                        "--opt-code-size", "-o", assembly], input=preprocessed, cwd=stage, env=env, check=True)
        absolute_ram_definitions((stage / assembly).read_text())
        if re.search(rb"(?im)^\s*\.(?:include|incbin)\b", (stage / assembly).read_bytes()):
            raise ValueError("undeclared assembler input in SDCC source")
        subprocess.run([tools["helpers"]["sdas8051"], "-plosgffw", obj, assembly], cwd=stage, env=env, check=True)
        objects.append(obj)
        for symbol, record in re.findall(r"^S (\S+) (Ref|Def)[0-9A-Fa-f]+$", (stage / obj).read_text(), re.M):
            symbols.append((key, symbol, "U" if record == "Ref" else "D"))
    check_symbol_dependencies(plan, symbols)
    # Keep the linker's response and intermediate files outside the published image.
    work = stage / "linked-sdcc"
    work.mkdir()
    run_driver(tools["sdcc"], [*TARGET_MODE, "--out-fmt-ihx", *layout_flags(plan),
                             "--nostdlib", "--lib-path", "sdcc-lib", "-o", "linked-sdcc/app.ihx", *objects,
                             *["-l" + name for name in LIBRARIES]], stage, env, tools["observed"],
               (tools["helpers"]["sdld"],))
    link_inputs = (work / "app.lk").read_text().splitlines()
    libraries = [line for line in link_inputs if line.startswith(("-k", "-l"))]
    inputs = [line for line in link_inputs if line and not line.startswith("-")]
    require(libraries == ["-k sdcc-lib", *["-l " + name for name in LIBRARIES]]
            and inputs == [str(obj) for obj in objects], "SDCC linker used undeclared object or library inputs")
    image = stage / "image"
    image.mkdir()
    for source, dest in (("app.ihx", "app.ihx"), ("app.map", "link.map"), ("app.mem", "memory.mem")):
        (work / source).rename(image / dest)
    return image


def verify_inputs(plan, stage, prepared, tools, env):
    for name, digest in tools["library_hashes"].items():
        require(file_hash(stage / "sdcc-lib" / name) == digest, f"staged SDCC runtime changed: {name}")
    tools["observed"].verify()


def ihex_image(path):
    image = {}
    base = 0
    complete = False
    for line in path.read_text(encoding="ascii").splitlines():
        if not line.startswith(":") or complete:
            raise ValueError("invalid Intel HEX framing")
        record = bytes.fromhex(line[1:])
        if len(record) < 5 or len(record) != record[0] + 5 or sum(record) % 256:
            raise ValueError("invalid Intel HEX length or checksum")
        address = int.from_bytes(record[1:3], "big")
        kind, payload = record[3], record[4:-1]
        if kind == 0:
            for offset, value in enumerate(payload, base + address):
                if offset in image:
                    raise ValueError(f"overlapping Intel HEX load at 0x{offset:x}")
                image[offset] = value
        elif kind in (2, 4) and address == 0 and len(payload) == 2:
            base = int.from_bytes(payload, "big") << (4 if kind == 2 else 16)
        elif kind == 1 and not address and not payload:
            complete = True
        else:
            raise ValueError(f"unsupported 8051 Intel HEX record {kind}")
    if not complete or not image:
        raise ValueError("incomplete 8051 Intel HEX image")
    return image


def absolute_ram_definitions(assembly):
    # SDCC emits uninitialized absolute RAM objects as an equate, with no
    # allocation size in the object, map or .mem. Do not silently count zero.
    attributes, area = set(), ""
    for line in assembly.splitlines():
        selected = re.match(r"\s*\.area\s+(\S+)\s+\(([^)]+)\)", line, re.I)
        if selected:
            area = selected[1]
            attributes = set(selected[2].upper().split(","))
        equate = re.match(r"\s*(_\w+)\s*=\s*0x([\da-f]+)\s*(?:;|$)", line, re.I)
        if equate and attributes & {"DATA", "XDATA", "BIT"}:
            address = int(equate[2], 16)
            # 8051 special-function registers and bits occupy a separate I/O space.
            if area == "RSEG" and "ABS" in attributes and 0x80 <= address <= 0xff:
                continue
            raise ValueError(f"SDCC absolute RAM symbol {equate[1]} at 0x{address:x}: allocation size unresolved")


def linked_areas(image, link_map):
    """Recover actual origins of the ASxxxx absolute areas printed at zero in the map."""
    absolute = {}
    header = r"(?m)^A (\S+) size ([\da-f]+) flags ([\da-f]+) addr ([\da-f]+)$"
    for obj in sorted((image.parent / "objects-sdcc").glob("*.rel")):
        for name, length, flags, origin in re.findall(header, obj.read_text(), re.I):
            if int(flags, 16) & 8 and int(length, 16):
                absolute.setdefault(name, []).append((int(origin, 16), int(length, 16)))
    # Multi-page symbol tables repeat the area header verbatim.
    row = r"(?m)^(\S+)[ \t]+([\da-f]+)\s+([\da-f]+) = +\d+\. bytes \(([^)]+)\)"
    for name, base, count, attrs in sorted(set(re.findall(row, link_map, re.I))):
        length = int(count, 16)
        if length:
            flags = set(attrs.split(","))
            parts = absolute.get(name, []) if "ABS" in flags else [(int(base, 16), length)]
            if sum(size for _, size in parts) != length:
                raise ValueError(f"unresolved absolute SDCC area {name}")
            for address, size in parts:
                yield name, address, address + size, flags


def inspect(plan, image, tools, env):
    report = (image / "memory.mem").read_text()
    memory = plan["hardware"]["memory"]
    selection = plan["build"]["config"]["memory"]
    sections = []

    def bank_range(role, name, start, end, category):
        window = selection[role]
        bank = memory[window]
        if not bank["origin"] <= start < end <= bank["origin"] + bank["size"]:
            raise ValueError(f"SDCC {name} [0x{start:x},0x{end:x}) outside {window}")
        sections.append(dict(name=name, address=start, size=end - start, category=category,
                             space=bank["space"], bank=window))

    # The internal map overlays register banks, direct and indirect data in
    # the same physical low RAM. Each cell belongs to one static object or pool.
    cells = {}
    for origin, row in re.findall(r"(?m)^0x([0-9a-fA-F]+):\|([^\r\n]+)\|\s*$", report):
        for address, cell in enumerate(row.split("|"), int(origin, 16)):
            if len(cell) != 1 or cell not in "0123TabcdefghijklmnopqrstuvwxyzBQISA " or address in cells:
                raise ValueError("invalid SDCC internal RAM allocation map")
            cells[address] = cell
    if not set(range(memory[selection["iram"]]["size"])) <= cells.keys():
        raise ValueError("incomplete SDCC internal RAM allocation map")
    internal = stack = 0
    for kind, run in itertools.groupby(sorted(cells), key=cells.get):
        addresses = list(run)
        if kind == " ":
            continue
        if addresses[-1] - addresses[0] + 1 != len(addresses):
            raise ValueError("noncontiguous SDCC internal RAM map")
        category = "stack-available" if kind == "S" else "static"
        bank_range("iram", kind, addresses[0], addresses[-1] + 1, category)
        if kind == "S":
            stack += len(addresses)
        else:
            internal += len(addresses)

    link_map = (image / "link.map").read_text()
    sizes = {"xdata_bytes": 0, "pdata_bytes": 0}
    external, absolute_internal, code_areas = [], [], []
    for name, start, end, flags in linked_areas(image, link_map):
        if "CODE" in flags:
            bank_range("code", name, start, end, "linker-area")
            code_areas.append((start, end))
        elif "XDATA" in flags:
            bank_range("xram", name, start, end, "static")
            external.append((start, end))
            sizes["pdata_bytes" if "PAG" in flags else "xdata_bytes"] += end - start
        elif "ABS" in flags:
            if "BIT" in flags or any(cells.get(address) != "A" for address in range(start, end)):
                raise ValueError(f"unresolved absolute SDCC internal RAM area {name}")
            absolute_internal.append((start, end))
    for ranges in (code_areas, external, absolute_internal):
        ordered = sorted(ranges)
        if any(right[0] < left[1] for left, right in zip(ordered, ordered[1:])):
            raise ValueError("overlapping SDCC allocations in the same address space")
    # Check the linker's summary independently. It reports the correct external
    # byte count even when its displayed range ignores an absolute area origin.
    for key, area in (("xdata_bytes", "EXTERNAL RAM"), ("pdata_bytes", "PAGED EXT. RAM")):
        row = rf"(?m)^[ \t]*{re.escape(area)}[ \t]+(?:0x[\da-f]+[ \t]+0x[\da-f]+[ \t]+)?(\d+)[ \t]+\d+[ \t]*$"
        summary = re.search(row, report, re.I)
        if not summary or int(summary[1]) != sizes[key]:
            raise ValueError(f"inconsistent SDCC {area} allocation report")

    # The flashed addresses and the linked CODE areas are independent evidence.
    loaded = sorted(ihex_image(image / "app.ihx"))
    for _, run in itertools.groupby(enumerate(loaded), key=lambda item: item[1] - item[0]):
        addresses = [address for _, address in run]
        bank_range("code", "Intel HEX", addresses[0], addresses[-1] + 1, "load")
    if not set(loaded) <= {address for start, end in code_areas for address in range(start, end)}:
        raise ValueError("Intel HEX contains bytes outside linked SDCC CODE areas")
    code = memory[selection["code"]]
    sizes["flash_bytes"] = max(end for _, end in code_areas) - code["origin"]
    sizes["flash_load_bytes"] = len(loaded)
    origin = memory[selection["xram"]]["origin"]
    sizes["xram_extent_bytes"] = max((end for _, end in external), default=origin) - origin
    sizes["xram_padding_bytes"] = sizes["xram_extent_bytes"] - sizes["xdata_bytes"] - sizes["pdata_bytes"]
    heap = r"(?m)^(?:C:|D:)?[ \t]+[0-9A-Fa-f]+[ \t]+(_(?:malloc|calloc|realloc|free)|___sdcc_heap(?:_(?:free|init|size))?)(?=\s|$)"
    sizes["heap_symbols"] = sorted(set(re.findall(heap, link_map)))
    sizes["iram_bytes"] = internal
    sizes["static_ram_bytes"] = internal + sizes["xram_extent_bytes"]
    return {**sizes, "sections": sections, "stack_available_bytes": stack,
            "stack_peak_bytes": None, "heap_peak_bytes": None}
