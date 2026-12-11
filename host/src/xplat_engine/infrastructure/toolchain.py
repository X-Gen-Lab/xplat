"""Fingerprint the complete set of GNU compiler executables selected for a build."""
import os
from pathlib import Path
import re
import shutil
import subprocess

from xplat_engine.infrastructure.files import file_hash, require, sha


def freeze_preprocessed(path, include_roots):
    """Lock the actual C input, including decisions such as __has_include.

    Rewrite only diagnostic linemarkers under known compiler search roots.
    An absolute path used as application data still influences the digest.
    """
    roots = sorted(((os.fsencode(root) + b"/", str(index).encode()) for index, root in enumerate(include_roots)),
                   key=lambda item: len(item[0]), reverse=True)

    def marker(match):
        for prefix, index in roots:
            if match[2].startswith(prefix):
                return match[1] + b"@xplat-system/" + index + b"/" + match[2][len(prefix):] + b'"'
        return match[0]

    original = path.read_bytes()
    content = re.sub(rb'^(#(?:line)?[ \t]+[0-9]+[ \t]+")(/[^"\n]*)"', marker, original, flags=re.M)
    if content != original:
        path.write_bytes(content)
    return sha(content)


def run_text(argv, env):
    return subprocess.check_output(argv, env=env, text=True).strip()


def system_includes(compiler, flags, env, cwd=None, *, language="c"):
    probe = subprocess.run([compiler, *flags, "-E", "-v", "-x", language, "-"], input="", cwd=cwd,
                           text=True, capture_output=True, env=env, check=True)
    _, found, after = probe.stderr.partition("#include <...> search starts here:")
    end = "End of search list."
    require(found and end in after, "cannot determine compiler system include roots")
    return [Path(os.path.abspath(Path(cwd or ".") / line.strip()))
            for line in after.split(end)[0].splitlines() if line.strip()]


def object_symbols(nm, objects, cwd, env):
    """Read externally visible definitions and references, attributed to their input source."""
    if not objects:
        return
    listing = subprocess.check_output([nm, "-A", "-P", "-g", *objects], cwd=cwd, env=env, text=True)
    for line in listing.splitlines():
        filename, _, record = line.rpartition(": ")
        fields = record.split()
        require(filename in objects and len(fields) >= 2, f"unrecognized GNU nm record: {line}")
        symbol, kind = fields[:2]
        if kind in {"w", "v"}:
            continue  # Optional undefined references.
        yield objects[filename], symbol, "weak" if kind in {"W", "V"} else kind


def fingerprint(tools, env):
    compiler = tools["gcc"]
    result = {}
    for key, path in tools.items():
        result[key] = {"version": run_text([path, "--version"], env).splitlines()[0],
                       "sha256": file_hash(path)}
    for key in ("cc1", "as", "ld", "collect2"):
        name = run_text([compiler, "-print-prog-name=" + key], env)
        location = shutil.which(name, path=env["PATH"])
        require(location, f"missing compiler helper: {key} ({name})")
        result[key] = {"sha256": file_hash(Path(location))}
    return result


def allocated_elf_sections(objdump, elf, env):
    """Read allocated BFD sections in wide format, including separate load addresses."""
    raw = subprocess.check_output([objdump, "-h", "-w", elf.name], cwd=elf.parent, env=env, text=True)
    for line in raw.splitlines():
        cols = line.strip().split(None, 7)
        if not cols or not cols[0].isdigit():
            continue
        require(len(cols) == 8, "cannot decode GNU ELF section: " + line)
        name, size, vma, lma = cols[1], int(cols[2], 16), int(cols[3], 16), int(cols[4], 16)
        flags = set(cols[7].split(", "))
        if not size or "ALLOC" not in flags:
            continue
        loaded = "LOAD" in flags
        section = dict(name=name, size=size, vma=vma, lma=lma, alignment=cols[6], flags=sorted(flags),
                       file_payload_bytes=size if loaded else 0, placements=[])
        yield section


def build_env():
    # Ignore implicit make flags, compiler overrides and include paths from the shell.
    # PATH lookups keep their caller-relative meaning when a tool changes to the build stage.
    path = os.pathsep.join(os.path.abspath(entry or os.curdir)
                           for entry in os.environ.get("PATH", os.defpath).split(os.pathsep))
    return {"PATH": path, "LC_ALL": "C",
            "SOURCE_DATE_EPOCH": "315532800"}
