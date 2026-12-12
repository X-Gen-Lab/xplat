"""Freeze ESP-IDF component edges, source ownership and configuration provenance."""
from pathlib import PurePosixPath
import re

from xplat_engine.model.manifest import ProjectError, fields, strings


def _file(doc, ref, inputs, staged, *, directory=False):
    _, key, path = inputs.reference(ref, doc.origin, doc.path.parent, doc.key, directory_ref=directory)
    if not directory:
        inputs.record(key, path)
        staged.add(key)
    return key


def _dependencies(values, owner):
    names = strings(values, owner)
    for name in names:
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", name) or name.startswith("xp_") or name == "main":
            raise ProjectError(f"{owner}: invalid or reserved ESP-IDF dependency {name!r}")
    return names


def resolve_idf(plan, project, modules, inputs):
    config = plan["build"]["config"]
    if not (plan["build"]["backend"] == "native" and config.get("framework") == "esp-idf"):
        if any("esp_idf" in doc.data for doc in [project, *modules]):
            raise ProjectError("esp_idf declarations require an ESP-IDF target")
        return
    product = project.data.get("esp_idf", {})
    fields(product, set(), project.key + " esp_idf", {"defaults", "overrides", "partitions", "managed_lock"})
    staged = set()
    layers = []
    for key in ("kconfig", "soc_defaults", "board_defaults"):
        if key in plan["build"]["files"]:
            layers.append({"owner": key, "file": plan["build"]["files"][key]})
    packages = plan["packages"]
    names = {name: "main" if name == plan["application"] else "xp_" + re.sub("[.-]", "_", name)
             for name in packages}
    if len(set(names.values())) != len(names):
        raise ProjectError("ESP-IDF component name collision in selected modules")
    components = {}
    for doc in modules:
        name = doc.data["id"]
        spec = doc.data.get("esp_idf", {})
        fields(spec, set(), doc.key + " esp_idf", {"requires", "priv_requires", "priv_include_dirs",
                                                  "kconfig", "defaults", "ldfragments"})
        public = _dependencies(spec.get("requires", []), name)
        private = _dependencies(spec.get("priv_requires", []), name)
        if public & private:
            raise ProjectError(f"{name}: public and private requirements conflict: {sorted(public & private)}")
        if name == plan["application"]:
            private.update(_dependencies(config["requires"], name) - public)
        package = packages[name]
        public.update(names[edge] for edge in plan["module_graph"][name])
        includes = {_file(doc, ref, inputs, staged, directory=True) for ref in doc.data.get("include_dirs", [])}
        if not includes:
            includes = {str(PurePosixPath(key).parent) for key in package["headers"]}
        priv = {_file(doc, ref, inputs, staged, directory=True)
                for ref in strings(spec.get("priv_include_dirs", []), name)}
        if priv - includes:
            raise ProjectError(f"{name}: private directories must be listed in include_dirs")
        files = {"sources": list(package["sources"]), "include_dirs": sorted(includes - priv),
                 "priv_include_dirs": sorted(priv), "requires": sorted(public), "priv_requires": sorted(private),
                 "ldfragments": sorted(_file(doc, ref, inputs, staged)
                                       for ref in strings(spec.get("ldfragments", []), name))}
        if "kconfig" in spec:
            files["kconfig"] = _file(doc, spec["kconfig"], inputs, staged)
        if "defaults" in spec:
            layers.append({"owner": name, "file": _file(doc, spec["defaults"], inputs, staged)})
        components[names[name]] = files
    # Board and generated bindings are application translation units. They are
    # visible to the other modules only through declared contract headers.
    owned = {key for pkg in packages.values() for key in pkg["sources"]}
    components["main"]["sources"].extend(sorted(set(plan["sources"]) - owned))
    owned_dirs = {key for part in components.values() for role in ("include_dirs", "priv_include_dirs")
                  for key in part[role]}
    components["main"]["priv_include_dirs"].extend(sorted(set(plan["include_dirs"]) - owned_dirs))
    if "defaults" in product:
        layers.append({"owner": "product", "file": _file(project, product["defaults"], inputs, staged)})
    overrides = sorted(strings(product.get("overrides", []), project.key))
    if not all(re.fullmatch("CONFIG_[A-Za-z0-9_]+", key) for key in overrides):
        raise ProjectError("expected CONFIG_ symbols in esp_idf.overrides")
    partitions = _file(project, product["partitions"], inputs, staged) if "partitions" in product else None
    managed = (_managed(plan, project, product["managed_lock"], inputs, staged, components)
               if "managed_lock" in product else {})
    plan["esp_idf"] = {"components": components, "managed": managed, "layers": layers, "overrides": overrides,
                       "partitions": partitions, "files": sorted(staged)}
    plan["inputs"] = dict(sorted(inputs.digests.items()))


def _managed(plan, project, ref, inputs, staged, components):
    """Import a materialized Component Manager lock, never invoke a solver during resolution."""
    from xplat_engine.infrastructure.files import require
    from xplat_engine.model.targets import declaration
    lock = declaration(inputs, ref, project.origin, project.path.parent, "managed lock")
    data = lock.data
    fields(data, {"schema", "sdk_commit", "target", "components", "metadata"}, lock.key)
    cfg = plan["build"]["config"]
    require(data["schema"] == 1 and data["target"] == cfg["board"] and data["sdk_commit"] == cfg["sdk_commit"],
            "managed dependency lock targets a different chip or SDK")
    fields(data["metadata"], {"dependencies.lock", "idf_component.yml"}, lock.key)
    require(isinstance(data["components"], dict) and data["components"], "empty managed lock")

    def checked(relative, digest):
        key = _file(lock, relative, inputs, staged)
        require(inputs.paths[key] == lock.path.parent / relative and ".." not in PurePosixPath(relative).parts,
                f"managed dependency escapes its lock: {relative}")
        require(inputs.digests[key] == digest, f"managed component digest changed: {relative}")
        return key

    for key, digest in data["metadata"].items():
        checked(key, digest)
    managed = {}
    for name, row in data["components"].items():
        require(re.fullmatch(r"[a-zA-Z0-9_-]+__[a-zA-Z0-9_-]+", name) and name not in components,
                f"invalid managed name: {name}")
        fields(row, {"component_hash", "files", "licenses", "priv_requires", "requires", "source", "sources",
                     "version"}, name)
        require(row["source"]["type"] == "service" and row["licenses"] and
                set(row["licenses"] + row["sources"] + ["CMakeLists.txt", ".component_hash"]) <= row["files"].keys(),
                f"incomplete managed component input: {name}")
        keys = {path: checked(f"{name}/{path}", digest) for path, digest in row["files"].items()}
        require(inputs.paths[keys[".component_hash"]].read_text().strip() == row["component_hash"],
                f"component identity differs: {name}")
        sources = [keys[path] for path in row["sources"]]
        require(not set(sources).intersection(plan["sources"]), f"duplicate managed translation unit: {name}")
        plan["sources"].extend(sources)
        plan["headers"].extend(key for key in keys.values() if key.endswith((".h", ".hpp", ".inc", ".hh")))
        managed[name] = {**{k: row[k] for k in ("version", "component_hash", "source", "requires", "priv_requires")},
                         "licenses": [keys[path] for path in row["licenses"]], "sources": sources,
                         "root": str(PurePosixPath(keys["CMakeLists.txt"]).parent)}
    reached = set()
    pending = list(components.values())
    while pending:
        row = pending.pop()
        for edge in row["requires"] + row["priv_requires"]:
            if edge in managed and edge not in reached:
                reached.add(edge)
                pending.append(managed[edge])
    require(set(managed) == reached, f"unreachable managed components: {sorted(set(managed) - reached)}")
    return managed
