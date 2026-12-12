"""Bind Universal Boot Host file-model results to a verified Linux product.

Host executables are opaque transport payloads. This model runs the actual
Universal Boot C state machine, never the transferred ELF or an ESP boot path.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile


def require(valid, message):
    if not valid:
        raise ValueError(message)


def call(*args, code=0):
    process = subprocess.run(args, text=True, capture_output=True, timeout=45)
    require(process.returncode == code, f"{args[0]} exited {process.returncode}: {process.stderr[-800:]}")
    return process.stdout.strip()


def replay(work, cli, archive, digest, native):
    raw = archive.read_bytes()
    require(sha256(raw).hexdigest() == digest, "unexpected product digest")
    snapshot = work / "product.zip"
    snapshot.write_bytes(raw)
    call(*cli, "verify", "--product", Path(__file__).resolve().parents[1] / "host-system.json",
         "--archive", snapshot, "--sha256", digest)
    host, tools = call("uff-update", "--version"), call("uff-image", "--version")
    require(host == "1.0.0-rc.9" and tools == "1.0.0-rc.5", "use the tested host and image tools")
    private, public = work / "ephemeral.pem", work / "test.pub"
    call("uff-image", "keygen", "--private", private, "--public", public)
    arguments = ("uff-update", "--native", native, "--flash", work / "medium.bin", "--strategy", "swap",
                 "--public-key", public)
    capabilities = json.loads(call(*arguments, "capabilities"))
    require(capabilities["strategy"] == "SWAP" and capabilities["rollback"], "missing SWAP rollback")
    events = []
    with ZipFile(BytesIO(raw)) as product:
        for counter, (name, health, expected, code) in enumerate((
                ("peer", "pass", "CONFIRMED", 0),
                ("gateway", "rollback", "ROLLED_BACK", 1)), start=1):
            payload = product.read(f"images/{name}/app.elf")
            executable, image = work / f"{name}.elf", work / f"{name}.ufi"
            executable.write_bytes(payload)
            call("uff-image", "pack", "--private", private, "--input", executable,
                 "--output", image, "--vendor", "1", "--product", "1", "--component", "1",
                 "--version", f"1.0.{counter}", "--counter", str(counter), "--key-id", "1",
                 "--link-address", "relocatable")
            call("uff-image", "verify", "--public", public, "--input", image)
            transaction = 10 + counter
            result = json.loads(call(*arguments, "--maintenance", "--self-test", health,
                                     "--transaction", str(transaction), "upgrade", image, code=code))
            require(result["last_result"] == expected and result["confirmed"] == (code == 0),
                    "upgrade conclusion differs from the model")
            # Both reads reopen the file-backed device in a new process.
            state = json.loads(call(*arguments, "status"))
            installed = json.loads(call(*arguments, "image"))
            require(state["transaction"] == transaction and state["phase"] == "IDLE"
                    and state["last_result"] == expected and state["security_floor"] == 1
                    and state["manifest_digest"] == result["manifest_digest"]
                    and state["confirmed_manifest_digest"] == installed["manifest_digest"]
                    and installed["payload_digest"] == sha256(product.read("images/peer/app.elf")).hexdigest(),
                    "persistent identity differs after process restart")
            if code:
                require(state["manifest_digest"] != installed["manifest_digest"], "rollback retained failed trial")
            events.append({"input": name, "sha256": sha256(payload).hexdigest(), "state": state,
                           "installed": installed, "returncode": code})
    print(json.dumps({"scope": "UFF native file model only", "archive_sha256": digest,
                      "host": host, "tools": tools, "native_sha256": sha256(native.read_bytes()).hexdigest(),
                      "capabilities": capabilities, "events": events}, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", required=True, type=Path, help="trusted build of the upstream C uff_native model")
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--sha256", required=True, help="trusted host-system ZIP digest")
    parser.add_argument("--cli", nargs="+", default=["xplat"])
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        replay(Path(folder), args.cli, args.archive, args.sha256, args.native.resolve(strict=True))
