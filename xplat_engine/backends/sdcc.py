"""Build Intel HEX from the frozen MCS-51 plan with SDCC's small memory model."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from xplat_engine.backends import check_symbol_dependencies, compiler_inputs as source_inputs
from xplat_engine.toolchain import freeze_preprocessed

LIBRARIES = ("mcs51", "libsdcc", "libint", "liblong", "libfloat")
TARGET_MODE = ("-mmcs51", "--model-small")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def compiler_abi(sdcc, env):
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
        subprocess.run([sdcc, *TARGET_MODE, "--std-c99", "--out-fmt-ihx",
                        "-o", "abi.ihx", "abi.c"], cwd=work, env=env, check=True)
        image = {}
        for line in (work / "abi.ihx").read_text(encoding="ascii").splitlines():
            record = bytes.fromhex(line.removeprefix(":"))
            if len(record) < 5 or len(record) != record[0] + 5 or sum(record) % 256:
                raise ValueError("invalid Intel HEX in the SDCC ABI probe")
            if record[3] == 0:
                origin = int.from_bytes(record[1:3], "big")
                image.update(enumerate(record[4:-1], origin))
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
    abi = compiler_abi(sdcc, env)
    validate_abi(plan, abi)
    records = {"version": version, "abi": abi, "helpers": {k: digest(p) for k, p in helpers.items()},
               "libraries": {k: digest(p) for k, p in libraries.items()}}
    return {"sdcc": sdcc, "assembler": helpers["sdas8051"], "include": groups.get("includedir", []),
            "libraries": libraries, "library_hashes": records["libraries"]}, records


def prepare(plan, stage, tools, env):
    flags = [*TARGET_MODE, "--std-c99", "--opt-code-size"]
    includes = ["-I" + key for key in plan["include_dirs"]]
    allowed = source_inputs(plan, stage)
    compiler_inputs = {}
    (stage / "objects-sdcc").mkdir()
    prepared = []
    for index, source in enumerate(plan["sources"]):
        command = [tools["sdcc"], *flags, *includes]
        dep = subprocess.check_output([*command, "-M", source], cwd=stage, env=env, text=True)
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
                    compiler_inputs[f"system/{number}/{path.relative_to(root).as_posix()}"] = digest(path)
                    break
            else:
                raise ValueError(f"undeclared SDCC compiler input: {name} for {source}; check module dependencies")
        output = Path("objects-sdcc") / f"unit{index}.i"
        with (stage / output).open("wb") as dest:
            subprocess.run([*command, "-E", source], cwd=stage, env=env, stdout=dest, check=True)
        compiler_inputs["translation/" + source] = freeze_preprocessed(stage / output, tools["include"])
        prepared.append(output)
    # Give the linker relocatable, locked library paths. Its map then names
    # identical inputs in different SDK installations and checkout locations.
    libdir = stage / "sdcc-lib"
    libdir.mkdir()
    for name, path in tools["libraries"].items():
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != tools["library_hashes"][name]:
            raise ValueError(f"SDCC runtime changed during configuration: {name}")
        (libdir / name).write_bytes(data)
    return prepared, compiler_inputs


def build(plan, stage, prepared, tools, env):
    objects = []
    symbols = []
    for key, source in zip(plan["sources"], prepared):
        assembly, obj = source.with_suffix(".asm"), source.with_suffix(".rel")
        with (stage / source).open("rb") as preprocessed:
            subprocess.run([tools["sdcc"], "--c1mode", *TARGET_MODE, "--std-c99",
                            "--opt-code-size", "-o", assembly], stdin=preprocessed, cwd=stage, env=env, check=True)
        if re.search(rb"(?im)^\s*\.(?:include|incbin)\b", (stage / assembly).read_bytes()):
            raise ValueError("undeclared assembler input in SDCC source")
        subprocess.run([tools["assembler"], "-plosgffw", obj, assembly], cwd=stage, env=env, check=True)
        objects.append(obj)
        for symbol, record in re.findall(r"^S (\S+) (Ref|Def)[0-9A-Fa-f]+$", (stage / obj).read_text(), re.M):
            symbols.append((key, symbol, "U" if record == "Ref" else "D"))
    check_symbol_dependencies(plan, symbols)
    # Keep the linker's response and intermediate files outside the published image.
    work = stage / "linked-sdcc"
    work.mkdir()
    subprocess.run([tools["sdcc"], *TARGET_MODE, "--out-fmt-ihx", *layout_flags(plan),
                    "--nostdlib", "--lib-path", "sdcc-lib", "-o", "linked-sdcc/app.ihx", *objects,
                    *["-l" + name for name in LIBRARIES]], env=env, cwd=stage, check=True)
    image = stage / "image"
    image.mkdir()
    for source, dest in (("app.ihx", "app.ihx"), ("app.map", "link.map"), ("app.mem", "memory.mem")):
        (work / source).rename(image / dest)
    return image


def inspect(plan, image, tools, env):
    report = (image / "memory.mem").read_text()
    cells = re.findall(r"(?m)^0x[0-9a-fA-F]+:\|([^\r\n]+)\|\s*$", report)
    if not cells:
        raise ValueError("missing SDCC internal RAM allocation map")
    # DSEG's reported extent includes bank and overlay reservations. The memory
    # chart marks each byte exactly once, including the register banks.
    internal = sum(cell not in (" ", "S") for row in cells for cell in row.split("|"))
    sizes = {}
    for key, area in (("flash_bytes", "ROM/EPROM/FLASH"), ("xdata_bytes", "EXTERNAL RAM"),
                      ("pdata_bytes", "PAGED EXT. RAM")):
        pattern = rf"(?m)^\s*{re.escape(area)}\s+(?:(?:0x\w+)\s+(?:0x\w+)\s+)?(\d+)\s+\d+\s*$"
        found = re.search(pattern, report)
        if not found:
            raise ValueError(f"missing SDCC resource measurement: {area}")
        sizes[key] = int(found.group(1))
    link_map = (image / "link.map").read_text()
    # Match linked definitions, including the SDCC small-model heap anchors.
    heap = r"(?m)^(?:C:|D:)?[ \t]+[0-9A-Fa-f]+[ \t]+(_(?:malloc|calloc|realloc|free)|___sdcc_heap(?:_(?:free|init|size))?)(?=\s|$)"
    sizes["heap_symbols"] = sorted(set(re.findall(heap, link_map)))
    sizes["iram_bytes"] = internal
    sizes["static_ram_bytes"] = internal + sizes["xdata_bytes"] + sizes["pdata_bytes"]
    return sizes
