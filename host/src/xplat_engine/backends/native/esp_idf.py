"""Resolve the application processor from the pinned ESP-IDF release."""
import ast
import json
from pathlib import Path
import re

from xplat_engine.infrastructure.files import file_hash, require
from xplat_engine.infrastructure.toolchain import run_text


# ELF e_machine and predefined macro, keyed by GNU target tuple, not by chip.
MACHINES = {"xtensa-esp-elf": (94, "__XTENSA__"), "riscv32-esp-elf": (243, "__riscv")}


def supported_targets(sdk):
    """Read the SDK's literal release list without executing idf.py or admitting preview chips."""
    constants = sdk / "tools/idf_py_actions/constants.py"
    for node in ast.parse(constants.read_bytes()).body:
        if isinstance(node, ast.Assign) and any(isinstance(name, ast.Name) and name.id == "SUPPORTED_TARGETS"
                                                for name in node.targets):
            targets = ast.literal_eval(node.value)
            require(isinstance(targets, list) and all(isinstance(t, str) and re.fullmatch(r"esp[a-z0-9]+", t)
                                                        for t in targets), "invalid ESP-IDF target list")
            return targets
    raise ValueError(f"missing SDK SUPPORTED_TARGETS in {constants}")


def target_toolchain(sdk, target):
    """The S2/S3 ULP toolchain also appears in tools.json. Select the CMake main compiler first."""
    require(target in supported_targets(sdk), f"{target}: unsupported stable ESP-IDF target")
    cmake = sdk / f"tools/cmake/toolchain-{target}.cmake"
    prefixes = re.findall(r"^\s*set\(_CMAKE_TOOLCHAIN_PREFIX\s+([a-z0-9-]+-)\s*\)", cmake.read_text(), re.M)
    require(len(prefixes) == 1, f"{target}: missing or ambiguous ESP-IDF toolchain prefix")
    prefix = prefixes[0]
    manifest = sdk / "tools/tools.json"
    entries = [tool for tool in json.loads(manifest.read_bytes())["tools"]
               if tool["name"] in MACHINES and target in tool["supported_targets"]
               and tool["name"].split("-", 1)[0] == prefix.split("-", 1)[0]]
    require(len(entries) == 1, f"{target}: ESP-IDF CMake compiler disagrees with tools.json")
    tool = entries[0]
    releases = [v for v in tool["versions"] if v["status"] == "recommended"]
    require(len(releases) == 1, f"{target}: missing or ambiguous recommended compiler")
    return {"prefix": prefix, "machine": tool["name"], "version": releases[0]["name"], "license": tool["license"],
            "definition_sha256": file_hash(cmake), "manifest_sha256": file_hash(manifest)}


def validate_compilers(plan, selection, tools, env):
    target = plan["build"]["config"]["board"]
    abi = plan.get("abi", {})
    require(abi.get("soc_id", target) == target, f"{target}: SDK target differs from physical SoC")
    machine = selection["machine"]
    macro = MACHINES[machine][1]
    require(abi.get("c_byte_bits", 8) == 8 and abi.get("endianness", "little") == "little",
            f"{target}: expected 8-bit bytes and little-endian data")
    for role, lang in (("cc", "c"), ("cxx", "c++")):
        compiler = tools[role]
        require(run_text([compiler, "-dumpmachine"], env) == machine, f"{role}: wrong GNU tuple for {target}")
        version = run_text([compiler, "--version"], env).splitlines()[0]
        require(f" {selection['version']})" in version or f" crosstool-ng-{selection['version']})" in version,
                f"{target}: expected SDK compiler {selection['version']}, found {version}")
        macros = run_text([compiler, "-dM", "-E", "-x", lang, "/dev/null"], env)
        if machine == "xtensa-esp-elf":
            require(run_text([compiler, "-print-multi-directory"], env) == target,
                    f"{role}: compiler multilib does not match {target}")
            require("#define __XTENSA_WINDOWED_ABI__ 1" in macros.splitlines() and
                    abi.get("call_abi", "windowed") == "windowed", f"{target}: expected Xtensa windowed ABI")
        for fact in (f"{macro} 1", "__CHAR_BIT__ 8", "__SIZEOF_POINTER__ 4", "__BYTE_ORDER__ __ORDER_LITTLE_ENDIAN__"):
            require(f"#define {fact}" in macros.splitlines(), f"{target}: {role} ABI mismatch for {fact}")


def validate_isa(abi, machine, arguments, build):
    """Reconcile ISA and calling convention with the flags used for each C and C++ unit."""
    if machine != "riscv32-esp-elf":
        return
    flags = []
    for arg in arguments:
        if arg.startswith("@"):
            source = (build / arg[1:]).resolve()
            require(source.parent == build / "toolchain" and source.name in {"cflags", "cxxflags"},
                    f"unexpected ESP-IDF compiler response: {arg}")
            flags.extend(source.read_text().split())
        else:
            flags.append(arg)
    for key, prefix, default in (("isa", "-march=", ""), ("call_abi", "-mabi=", "ilp32")):
        values = [flag[len(prefix):].split("_")[0] for flag in flags if flag.startswith(prefix)]
        effective = values[-1] if values else default
        require(effective and abi.get(key, effective) == effective,
                f"RISC-V {key} mismatch: expected {abi.get(key)!r}, actual {effective!r}")


def check_elf(path: Path, machine):
    with path.open("rb") as f:
        header = f.read(20)
    require(len(header) == 20 and header[:6] == b"\x7fELF\x01\x01" and
            int.from_bytes(header[18:20], "little") == MACHINES[machine][0],
            f"{path.name}: expected little-endian 32-bit {machine} ELF")
