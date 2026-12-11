"""Pin and materialize the three MIT upstream inputs used by the G474 build."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile


HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parents[1] / "platform/dependencies/cache/g474boot-sources.tar.gz"
LOCK = HERE / "sources.lock.json"


def bundle(uff, bear, tools):
    tree = {}
    for item in ("CMakeLists.txt", "LICENSE", "VERSION", "cmake", "include/uff", "src", "sdk/app",
                 "platform/ports/storage/spi_nor.c", "platform/ports/arch/cortex_m", "examples/firmware/startup.S",
                 "examples/firmware/boot_main.c", "examples/firmware/reference.h",
                 "platform/ports/vendor/stm32/stm32_port.h", "platform/ports/vendor/stm32/stm32_image.c",
                 "platform/ports/vendor/stm32/write_policy.c", "tools/config/board_config.py"):
        base = uff / item
        for f in base.rglob("*") if base.is_dir() else [base]:
            if f.is_file():
                tree["uff/" + str(f.relative_to(uff))] = f.read_bytes()
    crypto = (uff / "src/image/CMakeLists.txt").read_text()
    includes = list((bear / "inc").glob("*.h")) + list((bear / "src").rglob("*.h"))
    for f in includes + [bear / "LICENSE.txt"] + [bear / x for x in re.findall(
            r"\$\{bearssl\}/(src/[a-zA-Z0-9_/]+\.c)", crypto)]:
        tree["uff/ext/bearssl/" + str(f.relative_to(bear))] = f.read_bytes()
    for name in ("uff_image.py", "LICENSE", "VERSION", "pyproject.toml"):
        tree["tools/" + name] = (tools / name).read_bytes()
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w", format=tarfile.USTAR_FORMAT) as out:
        for path, data in sorted(tree.items()):
            info = tarfile.TarInfo(path)
            info.size = len(data)
            out.addfile(info, io.BytesIO(data))
    return gzip.compress(packed.getvalue(), mtime=0)


def unpack(out):
    raw = ARCHIVE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != json.loads(LOCK.read_text())["archive_sha256"]:
        raise ValueError("G474 boot dependency archive hash mismatch")
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for member in archive:
            if not member.isfile() or not re.fullmatch(r"[A-Za-z0-9_.+/-]+", member.name):
                raise ValueError("unexpected archive member")
            target = dest / member.name
            if not target.resolve().is_relative_to(dest.resolve()) or target.is_symlink():
                raise ValueError("unsafe archive target")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(member).read())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repack", nargs=3, type=Path, metavar=("UFF", "BEARSSL", "UFF_TOOLS"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.repack:
        args.out.write_bytes(bundle(*args.repack))
    else:
        unpack(args.out)
