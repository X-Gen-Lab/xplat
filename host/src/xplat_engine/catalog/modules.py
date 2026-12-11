"""Read and validate module declarations without making provider choices."""
import re

from xplat_engine.model.device_binding import check_descriptors
from xplat_engine.model.manifest import (
    ProjectError, contracts, fields, identifier, identifiers, release_version, schema, strings,
)
from xplat_engine.model.modules import required_contracts
from xplat_engine.model.targets import abi_properties, declaration, hardware_claims


MODULE_FIELDS = {"schema", "kind", "id", "version", "sources", "headers", "dependencies",
                 "provides", "requires", "uses"}


def module_catalog(project, target, inputs):
    catalog = {}
    for owner in (project, target):
        for ref in sorted(strings(owner.data.get("manifests", []), f"{owner.key} manifests")):
            module = declaration(inputs, ref, owner.origin, owner.path.parent, f"{owner.key} manifest {ref}")
            data, key = module.data, module.key
            schema(data, MODULE_FIELDS, 2, key,
                   {"include_dirs", "abi", "device_requires", "device_bindings", "hardware_claims", "fixture_inputs"})
            name = data["id"]
            identifier(name, key)
            where = f"{key} ({name})"
            if name in catalog:
                if catalog[name].key == key:
                    continue
                raise ProjectError(f"{where}: duplicate module id already declared by {catalog[name].key}")
            if data["kind"] not in ("component", "provider"):
                raise ProjectError(f"{where}: expected kind component or provider")
            release_version(data["version"], where)
            for field in ("sources", "headers", "include_dirs"):
                strings(data.get(field, []), f"{where} {field}")
            for field in ("dependencies", "uses"):
                identifiers(data[field], f"{where} {field}")
            for field in ("requires", "provides"):
                contracts(data[field], f"{where} {field}")
            hardware_claims(data, where)
            fixture_inputs = data.get("fixture_inputs", {})
            if not isinstance(fixture_inputs, dict):
                raise ProjectError(f"{where}: fixture_inputs must name firmware buffers")
            for symbol, buffer in fixture_inputs.items():
                fields(buffer, {"space", "bytes"}, f"{where} fixture input {symbol}")
                if (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", symbol) or buffer["space"] != "xdata"
                        or type(buffer["bytes"]) is not int or not 1 <= buffer["bytes"] <= 65536):
                    raise ProjectError(f"{where}: invalid XDATA fixture input {symbol}")
            check_descriptors(data, where)
            abi_properties(data.get("abi", {}), where)
            if not isinstance(data.get("device_requires", {}), dict):
                raise ProjectError(f"{where}: device_requires must map instance aliases to contracts")
            for alias in data.get("device_requires", {}):
                identifier(alias, where)
            required_contracts(data)
            catalog[name] = module
    return catalog
