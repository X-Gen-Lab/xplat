"""Restore upstream code in a disposable project and exercise Compact end to end."""
import argparse
import hashlib
import json
from pathlib import Path
import select
import shutil
import socket
import subprocess
import tempfile


def verify(operation, message):
    if not operation:
        raise ValueError(message)


def run(cli, registry, lock, work):
    consumer = work / "consumer"
    shutil.copytree(Path(__file__).resolve().parents[1], consumer)
    subprocess.run([*cli, "registry", "restore", "--registry", registry, "--lock", lock,
                    "--dest", consumer / "vendor"], cwd=work, check=True)
    for project in ("compact", "host"):
        for operation in (["configure"], ["test", "--locked"]):
            subprocess.run([*cli, *operation, "--project", consumer / (project + ".json"),
                            "--out-dir", work / project], check=True, cwd=work)
    bridge, gateway = (work / project / "current/app.elf" for project in ("compact", "host"))
    symbols = subprocess.check_output(["nm", "--defined-only", bridge], text=True)
    required = {"nx_crc_update", "xplat_checksum_crc16_update", "xlink_compact_decode", "xplat_velocity_decode"}
    verify(required <= {line.split()[-1] for line in symbols.splitlines() if line}, "missing upstream code")
    source = bytes.fromhex("0403020138ff2c01f223")
    config = work / "gateway.bin"
    with socket.socket() as upstream:
        upstream.bind(("127.0.0.1", 0))
        upstream.settimeout(5)
        upstream.listen()
        subprocess.run([gateway, "config", config, str(upstream.getsockname()[1]), "3000"], check=True)
        with subprocess.Popen([gateway, "serve", config], stdout=subprocess.PIPE, text=True) as process:
            try:
                verify(select.select([process.stdout], [], [], 5)[0], "gateway did not initialize")
                peer_port = process.stdout.readline().strip().split("port=")[1]
                with upstream.accept()[0] as connection:
                    connection.settimeout(5)
                    for record in (source[:-1], source + b"\x00", source[:-1] + b"\x22"):
                        invalid = subprocess.run([bridge, peer_port, "17"], input=record, timeout=4)
                        verify(invalid.returncode == 2, "invalid Compact record accepted")
                    subprocess.run([bridge, peer_port, "17"], input=source, check=True, timeout=4)
                    with connection.makefile("rb") as stream:
                        sample = json.loads(stream.readline())
                    verify(sample == dict(node=2, boot=17, sequence=0x01020304, value=0xff38, flags=0),
                           f"unexpected chassis telemetry {sample}")
            finally:
                process.terminate()
                try:
                    verify(process.wait(timeout=5) == 0, "gateway cancellation failed")
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
    print(json.dumps({"elf_sha256": hashlib.sha256(bridge.read_bytes()).hexdigest(),
                      "symbols": sorted(required), "sample": sample}, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", required=True, type=Path)
    parser.add_argument("--lock", required=True, type=Path)
    parser.add_argument("--cli", nargs="+", default=["xplat"])
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        run(args.cli, args.registry.resolve(), args.lock.resolve(), Path(folder))
