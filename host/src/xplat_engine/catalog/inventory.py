"""Read the descriptions exposed by the hardware and component inventory commands."""
from xplat_engine.catalog.modules import validate_module
from xplat_engine.catalog.targets import list_targets
from xplat_engine.model.manifest import Inputs, read_document


def hardware_inventory(root, project_path):
    packages = {}
    for category in ("architectures", "cores", "socs", "parts", "modules", "boards"):
        entries = []
        for path in sorted((root / "platform/hardware" / category).rglob("*.json")):
            data = read_document(path)
            if isinstance(data, dict) and "id" in data:
                entry = {"id": data["id"], "manifest": path.relative_to(root).as_posix()}
                if "revision" in data:
                    entry["revision"] = data["revision"]
                entries.append(entry)
        packages[category] = entries
    return dict(packages, targets=list_targets(root, project_path))


def component_inventory(root):
    rows = []
    inputs = Inputs(root, root)
    for directory in ("platform/components", "platform/contracts", "platform/providers"):
        for path in sorted((root / directory).rglob("*.json")):
            data = read_document(path)
            if (not isinstance(data, dict) or data.get("schema") != 2
                    or data.get("kind") not in ("component", "provider")):
                continue
            manifest = "platform/" + path.relative_to(root).as_posix()
            validate_module(data, manifest)
            row = {key: data[key] for key in ("id", "kind", "version")}
            row["manifest"] = manifest
            for field in ("sources", "headers"):
                row[field] = [inputs.reference(name, "platform", path.parent, row["manifest"])[1]
                              for name in data[field]]
            if row["sources"] or row["headers"]:
                rows.append(row)
    return sorted(rows, key=lambda row: (row["id"], row["manifest"]))
