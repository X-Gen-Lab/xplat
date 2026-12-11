"""Collect the pinned native SDK archives before running Python build backends."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from tempfile import NamedTemporaryFile
from urllib.parse import unquote, urlsplit


INPUT = re.compile(r"([\w.-]+)==(\S+) --hash=sha256:([a-f0-9]{64}) # (https://files\.pythonhosted\.org/packages/[\w./+-]+)")


def inputs(locks):
    for lock in locks:
        for line in lock.read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            entry = INPUT.fullmatch(line)
            if entry is None:
                raise ValueError(f"invalid pinned input in {lock}: {line}")
            yield entry.groups()


def verify(path, digest):
    with path.open("rb") as stream:
        check = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            check.update(block)
    actual = check.hexdigest()
    if actual != digest:
        raise ValueError(f"SHA-256 differs for {path.name}: {actual} != {digest}")


def collect(cache, locks):
    cache.mkdir(parents=True, exist_ok=True)
    local = []
    for link in shlex.split(os.environ.get("PIP_FIND_LINKS", "")):
        url = urlsplit(link)
        if url.scheme in ("", "file") and not url.netloc:
            local.append(Path(unquote(url.path)) if url.scheme else Path(link))
    offline = os.environ.get("PIP_NO_INDEX", "").lower() not in ("", "0", "false", "no", "off")
    for _, _, digest, url in inputs(locks):
        filename = url.rsplit("/", 1)[1]
        destination = cache / filename
        if destination.is_file():
            verify(destination, digest)
            continue
        source = next((p / filename for p in local if (p / filename).is_file()), None)
        with NamedTemporaryFile(dir=cache, delete=False) as pending:
            temporary = Path(pending.name)
        try:
            if source is not None:
                shutil.copyfile(source, temporary)
            elif offline:
                raise ValueError(f"missing pinned archive in offline cache: {filename}")
            else:
                subprocess.run(["curl", "-fsSL", "--retry", "3", "--proto", "=https", "--proto-redir", "=https", url,
                                "-o", temporary], check=True)
            verify(temporary, digest)
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)


def verify_installed(lock):
    from importlib.metadata import distributions

    def name(value):
        return re.sub(r"[-_.]+", "-", value).lower()

    expected = sorted((name(pkg), version) for pkg, version, _, _ in inputs([lock]))
    actual = sorted((name(dist.metadata["Name"]), dist.version) for dist in distributions())
    if actual != expected:
        raise ValueError(f"installed native packages differ from {lock.name}; use a fresh SDK directory")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify-installed", type=Path)
    mode.add_argument("--cache", type=Path)
    parser.add_argument("locks", type=Path, nargs="*")
    args = parser.parse_args()
    try:
        if args.verify_installed and not args.locks:
            verify_installed(args.verify_installed)
        elif args.cache and args.locks:
            collect(args.cache, args.locks)
        else:
            parser.error("supply --verify-installed LOCK or --cache DIR LOCK ...")
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"native Python inputs: {error}\n")
