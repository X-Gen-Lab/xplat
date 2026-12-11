#!/usr/bin/env python3
"""Verify a detached Ed25519 signature over a release file with a pinned public key."""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile


# RFC 8410 DER SubjectPublicKeyInfo for Ed25519, followed by the 32 public key octets.
ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")


def verify(package: Path, signature: Path, trusted_key: Path, expected_pin: str) -> None:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected_pin):
        raise ValueError("expected a 64-digit SHA-256 pin over DER SubjectPublicKeyInfo")
    if not package.is_file() or not signature.is_file():
        raise ValueError("release package and detached signature must be files")
    if signature.stat().st_size != 64:
        raise ValueError("Ed25519 signature must be 64 octets")
    public = subprocess.run(
        ["openssl", "pkey", "-pubin", "-in", str(trusted_key.resolve()), "-outform", "DER"],
        check=True, capture_output=True,
    ).stdout
    if len(public) != len(ED25519_SPKI_PREFIX) + 32 or not public.startswith(ED25519_SPKI_PREFIX):
        raise ValueError("expected an Ed25519 public key")
    if hashlib.sha256(public).hexdigest() != expected_pin.lower():
        raise ValueError("trusted public key differs from the configured pin")

    # Verify using the exact key material whose fingerprint was checked.
    with tempfile.TemporaryDirectory() as temporary:
        key = Path(temporary) / "trusted.der"
        key.write_bytes(public)
        result = subprocess.run(
            ["openssl", "pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER",
             "-inkey", str(key), "-in", str(package.resolve()), "-sigfile", str(signature.resolve())],
            capture_output=True,
        )
    if result.returncode:
        raise ValueError("release signature verification failed")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("signature", type=Path)
    parser.add_argument("--trusted-key", type=Path, required=True)
    parser.add_argument("--key-sha256", required=True, help="independently provisioned SPKI SHA-256 hex")
    args = parser.parse_args()
    try:
        verify(args.package, args.signature, args.trusted_key, args.key_sha256)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Rejected: {error}", file=sys.stderr)
        return 1
    print("Verified Ed25519 signature using the pinned public key.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
