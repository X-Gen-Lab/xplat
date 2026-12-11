"""Publish build state and reproducible archives under one output lock."""
import os
from pathlib import Path
import zipfile

from xplat_engine.infrastructure.files import encoded, file_lock, inventory, require, sha
from xplat_engine.model.build import OUTPUT_LOCK


ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


def package(image, name):
    require(name and name == Path(name).name, f"invalid package name: {name}")
    members = sorted(image.iterdir())
    with zipfile.ZipFile(image / (name + ".zip"), "w", compression=zipfile.ZIP_STORED) as archive:
        for member in members:
            item = zipfile.ZipInfo(member.name, ZIP_EPOCH)
            item.create_system = 3
            item.external_attr = (0o100755 if member.name == "app.elf" else 0o100644) << 16
            archive.writestr(item, member.read_bytes())


def publish(out, stage, plan, lock, image):
    # Aliases follow a single state pointer. Configure can advance the requested
    # plan while retaining the previous successful image.
    store = out / "generations"
    store.mkdir(exist_ok=True)
    state = stage / "state"
    state.mkdir()
    (state / "build-ir.json").write_bytes(plan)
    (state / "composition.json").symlink_to("build-ir.json")
    (state / "platform.lock").write_bytes(lock)
    previous = out / ".composition-state/current"
    bundle = previous.resolve() if previous.exists() else None
    if image is not None:
        files = inventory(image)
        bundle = store / ("image-" + sha(encoded(files)))
        if bundle.exists():
            require(inventory(bundle) == files, "published composition image is damaged")
        else:
            image.rename(bundle)
    if bundle:
        (state / "current").symlink_to(Path("..") / bundle.name)
    state_key = {"plan": sha(plan), "lock": sha(lock), "image": bundle.name if bundle else None}
    dest = store / ("state-" + sha(encoded(state_key)))
    if dest.exists():
        require((dest / "platform.lock").read_bytes() == lock and
                (dest / "composition.json").read_bytes() == plan and
                ((dest / "current").resolve() if (dest / "current").exists() else None) == bundle,
                "published composition state is damaged")
    else:
        state.rename(dest)
    for name in ("platform.lock", "build-ir.json", "composition.json", "current"):
        alias = out / name
        target = Path(".composition-state") / name
        if not os.path.lexists(alias):
            alias.symlink_to(target)
        else:
            require(alias.is_symlink() and alias.readlink() == target,
                    f"output already contains a different build layout: {alias}")
    pointer = stage / "next-state"
    pointer.symlink_to(Path("generations") / dest.name)
    os.replace(pointer, out / ".composition-state")
    return bundle


def output_lock(out, *, shared=False):
    return file_lock(out / OUTPUT_LOCK, shared=shared)
