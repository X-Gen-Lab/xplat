"""Build Intel HEX from the frozen MCS-51 plan with SDCC's small memory model."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess

LIBRARIES = ("mcs51", "libsdcc", "libint", "liblong", "libfloat")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def layout_flags(plan):
    config = plan["build"]["config"]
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
    output = subprocess.check_output([sdcc, "-mmcs51", "--model-small", "--print-search-dirs"],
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
    records = {"version": version, "helpers": {k: digest(p) for k, p in helpers.items()},
               "libraries": {k: digest(p) for k, p in libraries.items()}}
    return {"sdcc": sdcc, "assembler": helpers["sdas8051"], "include": groups.get("includedir", []),
            "libraries": libraries, "library_hashes": records["libraries"]}, records


def prepare(plan, stage, tools, env):
    flags = ["-mmcs51", "--model-small", "--std-c99", "--opt-code-size"]
    includes = ["-I" + key for key in plan["include_dirs"]]
    stage_inputs = {(stage / key).resolve() for key in plan["sources"] + plan["headers"]}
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
            if path in stage_inputs:
                continue
            for number, root in enumerate(tools["include"]):
                if path.is_relative_to(root):
                    compiler_inputs[f"system/{number}/{path.relative_to(root).as_posix()}"] = digest(path)
                    break
            else:
                raise ValueError(f"undeclared SDCC compiler input: {name}")
        output = Path("objects-sdcc") / f"unit{index}.i"
        with (stage / output).open("wb") as dest:
            subprocess.run([*command, "-E", source], cwd=stage, env=env, stdout=dest, check=True)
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
    for source in prepared:
        assembly, obj = source.with_suffix(".asm"), source.with_suffix(".rel")
        with (stage / source).open("rb") as preprocessed:
            subprocess.run([tools["sdcc"], "--c1mode", "-mmcs51", "--model-small", "--std-c99",
                            "--opt-code-size", "-o", assembly], stdin=preprocessed, cwd=stage, env=env, check=True)
        if re.search(rb"(?im)^\s*\.(?:include|incbin)\b", (stage / assembly).read_bytes()):
            raise ValueError("undeclared assembler input in SDCC source")
        subprocess.run([tools["assembler"], "-plosgffw", obj, assembly], cwd=stage, env=env, check=True)
        objects.append(obj)
    # Keep the linker's response and intermediate files outside the published image.
    work = stage / "linked-sdcc"
    work.mkdir()
    subprocess.run([tools["sdcc"], "-mmcs51", "--model-small", "--out-fmt-ihx", *layout_flags(plan),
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
