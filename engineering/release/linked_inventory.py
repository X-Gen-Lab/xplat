"""Trace static and dynamic members of the detached six-image software candidate."""
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile
from zipfile import ZipFile

from engineering.release.esp_delivery import describe_lock
from engineering.release.rc_inventory import KERNEL, KERNEL_COMMIT, UNKNOWN, identifier, json_data, relative, require
from engineering.release.release_sbom import sha
from xplat_engine.infrastructure.files import file_hash
from xplat_engine.verification.notices import linked_inputs


def checked(path, digest):
    require(path.is_file() and file_hash(path) == digest, f"wrong input digest: {path.name}")
    return path


def archive_members(path, members):
    names = subprocess.check_output(["ar", "t", path], text=True).splitlines()
    require(set(members) <= set(names), f"unknown linked members in {path.name}")


def compiler_archive(path, files):
    """Match deployed runtime and notice bytes against the upstream tool archive."""
    pending = dict(files)
    # The vendor tarball may encode multilib aliases as hard links.
    with tarfile.open(path, "r:*") as archive:
        for entry in archive:
            if entry.name in pending:
                require((entry.isfile() or entry.islnk()) and sha(archive.extractfile(entry).read()) == pending.pop(entry.name),
                        f"compiler archive differs: {entry.name}")
                if not pending:
                    return
    raise ValueError(f"missing toolchain inputs: {sorted(pending)}")


def elf_dependencies(elf):
    """Inspect DT_NEEDED and PT_INTERP without executing a packaged image."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "image.elf"
        path.write_bytes(elf)
        output = subprocess.check_output(["readelf", "-W", "-d", "-l", path], text=True, env={"LC_ALL": "C"})
    needed = re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", output)
    loader = re.findall(r"\[Requesting program interpreter: (.+?)\]", output)
    return {PurePosixPath(name).name: kind for kind, names in (("DT_NEEDED", needed), ("PT_INTERP", loader))
            for name in names}


def source_record(src, plan, path):
    """Project each retained compiler input onto its frozen source authority."""
    if path.startswith("archive/"):
        _, key, member = path.split("/", 2)
        archive = next(a for a in plan["archives"] if a["id"] == key)
        require(archive["sha256"] == sha(src.blob(KERNEL)), "unexpected source archive")
        return dict(name="FreeRTOS-Kernel", version=KERNEL_COMMIT,
                    location="git+https://github.com/FreeRTOS/FreeRTOS-Kernel.git@" + KERNEL_COMMIT,
                    declared="MIT", digest=archive["members"][member],
                    terms=["licenses/FreeRTOS-Kernel.txt", "licenses/FreeRTOS-Kernel-attribution.txt"])
    if path.startswith("sdk/"):
        _, name, _ = path.split("/", 2)
        identity = plan["build"]["source_sdk"]["identity"]["release"]["components"][name]
        return dict(name="STM32Cube " + name, version=identity["commit"], location=identity["source"],
                    declared=identity["license"]["spdx"], digest=plan["inputs"][path],
                    terms=["licenses/Cube-Notices.json"])
    if path.startswith("project/vendor/"):
        _, _, key, member = path.split("/", 3)
        package = json_data(src.blob("platform/dependencies/upstream.lock.json"))["packages"][key]
        digest = package["files"][member]["sha256"]
        require(plan["inputs"][path] == digest, "changed upstream source: " + path)
        return dict(name=key, version=package["commit"], declared=package["license"], digest=digest,
                    location="git+https://github.com/" + package["repository"] + ".git@" + package["commit"],
                    terms=["notices/" + {"nexus.algorithms.crc": "Nexus-LICENSE.txt",
                                         "xlink.compact": "XLink-Compact.json"}[key]])
    if path.startswith("generated/"):
        digest = sha(plan["generated"][path].encode())
    else:
        require(path.startswith(("project/", "platform/")), f"unknown source owner: {path}")
        name = path.replace("project/", "products/stm32-robot-controller/", 1).removeprefix("platform/")
        digest = sha(src.blob(name))
        require(plan["inputs"][path] == digest, "changed project source: " + path)
    return dict(name="XPlat", location=src.location, version=src.commit, digest=digest, terms=[])


def gnu_records(src, plan, tools, elf, link_map, terms):
    files = tools["runtime_files"]
    target = tools["compiler_target"]
    driver = "arm-none-eabi-gcc" if target == "arm-none-eabi" else "gcc"
    records = {}
    for path, members in linked_inputs(link_map, elf).items():
        obj = re.fullmatch(r"obj/([0-9]+)\.o", path)
        if obj:
            source = plan["sources"][int(obj[1])]
            record = dict(source_record(src, plan, source), source=source)
        else:
            name = PurePosixPath(path).name
            require(name in files, f"unlocked runtime object: {path}")
            resolved = subprocess.check_output([driver, *plan["build"]["config"]["abi"], "-print-file-name=" + name],
                                               text=True).strip()
            actual = checked(Path(resolved), files[name])
            require(actual.samefile(path), f"runtime path disagreement: {name}")
            if name.endswith(".a"):
                archive_members(actual, members)
            record = dict(name=name, version=tools["gcc"]["version"], digest=files[name],
                          location=UNKNOWN, source="GNU toolchain " + target, terms=[])
            if name == "libgcc.a":
                record.update(declared="GPL-3.0-or-later WITH GCC-exception-3.1",
                              terms=["licenses/GPL-3.txt", "licenses/GCC-runtime-exception.txt"])
            elif target.endswith("linux-gnu"):
                record.update(system_input(actual, name, terms))
        records[path] = dict(record, members=members, relationship="STATIC_LINK")
    for name, kind in elf_dependencies(elf).items():
        matches = [d for p, d in files.items() if PurePosixPath(p).name == name]
        require(len(matches) == 1, f"unlocked dynamic runtime: {name}")
        actual = subprocess.check_output([driver, "-print-file-name=" + name], text=True).strip()
        library = checked(Path(actual), matches[0])
        records[name] = dict(system_input(library, name, terms), name=name, digest=matches[0],
                             relationship="DYNAMIC_LINK", evidence=kind)
    return records


def system_input(path, name, terms):
    # Ubuntu shares the copyright files between runtime and development packages.
    if name.startswith(("crtbegin", "crtend")):
        provider, notice_owner = "libgcc-11-dev", "gcc-11-base"
    elif name in {"crt1.o", "Scrt1.o", "crti.o", "crtn.o"}:
        provider, notice_owner = "libc6-dev", "libc6"
    elif name in {"libc.so.6", "ld-linux-x86-64.so.2"}:
        provider = notice_owner = "libc6"
    else:
        raise ValueError("unclassified Host runtime: " + name)
    version = subprocess.check_output(["dpkg-query", "-W", "-f=${Version}", provider], text=True)
    notice = f"usr/share/doc/{notice_owner}/copyright"
    terms[notice] = Path("/" + notice).read_bytes()
    return dict(version=version, source=provider + " " + path.resolve().as_posix(),
                location="https://packages.ubuntu.com/" + provider, terms=[notice])


def idf_records(src, plan, tools, notice, inputs, terms):
    """Resolve the active SDK and compiler from their archive digests and the product lock."""
    sdk_commit = tools["sdk"]["commit"]
    releases = json_data(src.blob("platform/dependencies/sdk/releases.json"))["releases"]
    release = next(r for r in releases.values() if r["commit"] == sdk_commit)
    name = release["source"].rsplit("/", 1)[1]
    version = name.removeprefix("esp-idf-v").removesuffix(".zip")
    cache = inputs / f"idf{version}-cache"
    runtime = inputs / f"idf{version}-runtime"
    sdk = runtime / Path(name).stem
    compiler = tools["sdk_toolchain"]
    tc = runtime / relative(compiler["machine"])
    checked(tc / "bin" / relative(compiler["prefix"] + "gcc"), tools["cc"]["sha256"])
    manifest = checked(sdk / "tools/tools.json", compiler["manifest_sha256"])
    provider = next(t for t in json_data(manifest.read_bytes())["tools"] if t["name"] == compiler["machine"])
    selected = next(v for v in provider["versions"] if v["name"] == compiler["version"])["linux-amd64"]
    distribution = checked(cache / selected["url"].rsplit("/", 1)[1], selected["sha256"])
    tc_inputs, records = {}, {}
    with ZipFile(checked(cache / name, release["sha256"])) as archive:
        def sdk_bytes(key):
            content = archive.read(sdk.name + "/" + relative(key))
            require((sdk / key).read_bytes() == content, "different SDK input: " + key)
            return content

        sdk_bytes("tools/tools.json")
        for path, entry in notice["inputs"].items():
            members = entry["members"]
            filename = PurePosixPath(path).name
            record = dict(name=filename, relationship="STATIC_LINK", members=members, terms=[])
            if entry["origin"] == "toolchain":
                local = (tc / path.removeprefix("/XPLAT_TOOLCHAIN/")).resolve()
                key = local.relative_to(tc).as_posix()
                checked(local, entry["sha256"])
                if filename.endswith(".a"):
                    archive_members(local, members)
                record.update(name=("newlib " if "newlib" in str(entry["terms"]) else "") + filename,
                              location=selected["url"], source=key, version=compiler["version"],
                              digest=entry["sha256"], archive_sha256=selected["sha256"])
                tc_inputs[tc.name + "/" + key] = entry["sha256"]
                for key in entry["terms"]:
                    target = tc.name + "/" + relative(key)
                    terms[target] = (tc / key).read_bytes()
                    tc_inputs[target] = sha(terms[target])
                    record["terms"].append(target)
            elif entry["origin"] == "esp-idf":
                source = entry["source"]
                record.update(location=release["source"], version=sdk_commit, source=source,
                              archive_sha256=release["sha256"])
                if source == "components/bootloader/subproject/main":
                    record["source_sha256"] = sha(sdk_bytes(source + "/bootloader_start.c"))
                    require("bootloader_start.c.obj" in members, "missing bootloader entry object")
                if source.endswith(".a"):
                    record["digest"] = sha(sdk_bytes(source))
                    archive_members(sdk / source, members)
                notices = list(entry["terms"])
                if source == "components/freertos":
                    notices.append(source + "/FreeRTOS-Kernel/LICENSE.md")
                if source == "components/heap" and "tlsf.c.obj" in members:
                    key = source + "/tlsf"
                    revision = next(line.split()[0] for line in tools["sdk"]["gitlinks"] if line.endswith(" " + key))
                    code = sdk_bytes(key + "/tlsf.c")
                    header = code.split(b"*/", 1)[0].decode()
                    record["submodule"] = dict(name="tlsf", source=key, version=revision, sha256=sha(code),
                                               attribution=header, member="tlsf.c.obj")
                for key in notices:
                    target = sdk.name + "/" + key
                    terms[target] = sdk_bytes(key)
                    record["terms"].append(target)
            else:
                sources = {PurePosixPath(p).name + ".obj": p for p in entry["sources"]}
                require(set(members) <= sources.keys(), f"unidentified project component: {path}")
                record.update(version=src.commit, location=src.location, source=entry["component"])
                record["sources"] = {sources[m]: source_record(src, plan, sources[m]) for m in members}
            records[path] = record
    if tc_inputs:
        compiler_archive(distribution, tc_inputs)
    else:
        # Some SDK bootloaders link only SDK objects. Never inherit libc from the application.
        require(notice["role"] == "bootloader" and any(
            item["source"] == "components/bootloader/subproject/main" for item in records.values()),
            "no compiler runtime evidence")
    return records


def attach_inputs(inv, image, holder, records, terms):
    """Connect each selected byte source to its own ELF, including SDK-provided libraries."""
    for path, row in records.items():
        name = row["name"]
        key = image + "/" + path
        detail = (f"{row['source']}. See license-inventory.json: {image}/{path}. "
                  "Distribution blocked pending review of per-file terms.")
        sid = inv.pkg("Linked", key, name, row["version"], location=row["location"],
                      declared=row.get("declared", UNKNOWN), digest=row.get("digest"), details=detail)
        row["spdx_id"] = sid
        inv.relations.add((holder, row["relationship"], sid))
        for term in row["terms"]:
            require(term in terms, "missing used notice: " + term)
            notice = identifier("File", "inputs-and-attribution/" + term)
            inv.relations.add((notice, "DOCUMENTATION_OF", sid))
        for source, info in row.get("sources", {}).items():
            component = inv.pkg("LinkedSource", key + "/" + source, info["name"], info["version"],
                                location=info["location"], declared=info.get("declared", UNKNOWN),
                                digest=info["digest"], details=source)
            inv.relations.add((sid, "GENERATED_FROM", component))
            for term in info["terms"]:
                require(term in terms, "missing source notice: " + term)
                inv.relations.add((identifier("File", "inputs-and-attribution/" + term), "DOCUMENTATION_OF", component))
        if "submodule" in row:
            sub = row["submodule"]
            source = inv.pkg("Gitlink", sub["version"], sub["name"], sub["version"], digest=sub["sha256"],
                             details=sub["source"] + " " + sub["attribution"])
            inv.relations.add((sid, "GENERATED_FROM", source))


def image_inventory(src, inv, product, image, files, inputs, terms):
    prefix = "images/" + image + "/"
    elf = files[prefix + "app.elf"]
    link_map = files[prefix + "link.map"]
    plan = json_data(files[prefix + "build-ir.json"])
    lock = json_data(files[prefix + "platform.lock"])
    tools = lock["tools"]
    holder = inv.pkg("Image", image, image, src.layout.version, digest=sha(elf), details=prefix + "app.elf")
    inv.relations.add((product, "CONTAINS", holder))
    for name, item in tools.items():
        if isinstance(item, dict) and isinstance(item.get("sha256"), str):
            tool = inv.pkg("Tool", name + item["sha256"], name, item.get("version", UNKNOWN), digest=item["sha256"])
            inv.relations.add((tool, "BUILD_TOOL_OF", holder))
    details = {}
    if "sdk_toolchain" in tools:
        def payload(key, role, map_name, package):
            describe_lock(inv, package, lock)
            record = json_data(files[f"notices/{key}.linked.json"])
            actual = dict(elf_sha256=sha(files[prefix + role + ".elf"]),
                          binary_sha256=sha(files[prefix + role + ".bin"]),
                          map_sha256=sha(files[prefix + map_name]))
            require(record["role"] == role and all(record[k] == v for k, v in actual.items()),
                    f"unbound linked inputs: {key}")
            actual["inputs"] = idf_records(src, plan, tools, record, inputs, terms)
            return actual

        details = payload(image, "app", "link.map", holder)
        records = details["inputs"]
        key = image + ".bootloader"
        boot = inv.pkg("Image", key, key, src.layout.version, digest=sha(files[prefix + "bootloader.elf"]),
                       details=prefix + "bootloader.elf")
        inv.relations.add((product, "CONTAINS", boot))
        details["bootloader"] = payload(key, "bootloader", "bootloader.map", boot)
        attach_inputs(inv, key, boot, details["bootloader"]["inputs"], terms)
    else:
        records = gnu_records(src, plan, tools, elf, link_map.decode(), terms)
    used = {v["digest"] for v in records.values() if "digest" in v}
    for key, digest in tools.get("compiler_runtime_files", tools.get("runtime_files", {})).items():
        if digest not in used:
            dependency = inv.pkg("Runtime", key + digest, key, UNKNOWN, digest=digest,
                                 details="Locked compiler input, no allocated contribution observed.")
            inv.relations.add((dependency, "BUILD_DEPENDENCY_OF", holder))
    attach_inputs(inv, image, holder, records, terms)
    return details or dict(elf_sha256=sha(elf), map_sha256=sha(link_map), inputs=records)
