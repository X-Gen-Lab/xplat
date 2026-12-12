"""Record preprocessor inputs and object-symbol dependencies in the GNU backend."""
from collections import defaultdict
from contextlib import redirect_stdout
from hashlib import sha256
import importlib
import io
import json
from pathlib import Path
import posixpath
import re
import subprocess
import tempfile


def check_compiler(root, output, project, target, profile, add):
    """Observe the installed GNU backend's preprocessor inputs and linked object symbols."""
    gnu = importlib.import_module("xplat_engine.backends.gnu")
    cli = importlib.import_module("xplat_engine.cli")
    dependencies = gnu.dependency_names
    symbols = gnu.object_symbols
    result = {"project": project, "target": target, "profile": profile,
              "compiler": subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0]}
    observed = []
    inputs = {}

    def names(file):
        values = dependencies(file)
        if re.fullmatch(r"\d+\.d", file.name) and values:
            source = values[0]
            inputs[source] = sorted(set(values[1:]))
        return values

    def object_symbols(nm, objects, cwd, env):
        for entry in symbols(nm, objects, cwd, env):
            observed.append(entry)
            yield entry

    gnu.dependency_names = names
    gnu.object_symbols = object_symbols
    try:
        with tempfile.TemporaryDirectory(prefix="audit-host-", dir=output) as temporary:
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = cli.main(["build", "--project", str(root / project), "--target", target,
                                   "--profile", profile, "--out-dir", temporary])
            result["cli_exit"] = status
            if status:
                return result
            current = Path(temporary, "current")
            image = current / "app.elf"
            result["image_sha256"] = sha256(image.read_bytes()).hexdigest()
            result["artifact_resources"] = json.loads((current / "resources.json").read_text(encoding="utf-8"))
    finally:
        gnu.dependency_names = dependencies
        gnu.object_symbols = symbols

    def source_path(value):
        if value.startswith("platform/"):
            return value.removeprefix("platform/")
        if value.startswith("project/"):
            return posixpath.join(posixpath.dirname(project), value.removeprefix("project/"))
        return value

    for source, names in sorted(inputs.items()):
        for name in names:
            if name.startswith(("project/", "platform/")):
                add(source_path(source), source_path(name), "c-compiler-input", f"{project} ({target})")
    definitions = defaultdict(list)
    for source, symbol, kind in observed:
        if kind != "U":
            definitions[symbol].append((source, kind))
    for source, symbol, kind in observed:
        if kind != "U":
            continue
        for definition, linkage in definitions[symbol]:
            add(source_path(source), source_path(definition), "c-symbol-candidate",
                f"{symbol} ({linkage}) via GNU nm on {project} ({target})")
    result["translation_units"] = len(inputs)
    result["symbol_records"] = len(observed)
    return result
