"""Invalidate, anchor and verify a local attempt while its output lock is held."""
import json
from uuid import uuid4

from xplat_engine.infrastructure.files import encoded, file_lock, publish, require, sha


def _attempt_path(proof):
    return proof.with_suffix(".attempt.json")

def invalidate_test(proof):
    """Revoke the current attempt while holding its output lock."""
    _attempt_path(proof).unlink(missing_ok=True)
    proof.unlink(missing_ok=True)

def begin_test(proof, owner):
    """Give each attempt an identity separate from the reproducible evidence it may produce."""
    invalidate_test(proof)
    attempt = {"owner": str(owner.resolve()), "output": str(proof.parent.resolve()), "attempt": uuid4().hex}
    publish(_attempt_path(proof), encoded(attempt))
    return attempt

def complete_test(proof, attempt, evidence):
    """Commit the receipt bytes to the attempt only after a complete test."""
    data = encoded({**attempt, **evidence})
    publish(proof, data)
    publish(_attempt_path(proof), encoded({**attempt, "proof_sha256": sha(data)}))

def read_test_proof(proof, owner=None):
    """Check the local success receipt against the latest attempt under the output lock."""
    anchor = _attempt_path(proof)
    diagnostic = "no successful current test; run test again"
    require(all(path.is_file() and not path.is_symlink() for path in (proof, anchor)), diagnostic)
    attempt = json.loads(anchor.read_bytes())
    data = proof.read_bytes()
    require(isinstance(attempt, dict) and attempt.get("proof_sha256") == sha(data), diagnostic)
    record = json.loads(data)
    require(isinstance(record, dict) and all(isinstance(record.get(key), str) and
            record[key] and record[key] == attempt.get(key) for key in ("owner", "output", "attempt")), diagnostic)
    require(record["output"] == str(proof.parent.resolve()), "the current test belongs to another output")
    require(owner is None or record["owner"] == str(owner.resolve()),
            "the current test belongs to another project")
    return record

def revoke_test_outputs(owner, selected, proof_name, lock_name):
    """Revoke testing eligibility even if malformed input prevents selecting a default output."""
    parent = owner.parent / "build"
    if selected is not None:
        outputs = [selected.resolve()]
    elif parent.is_dir():
        outputs = sorted(p for p in parent.iterdir() if p.is_dir() and not p.is_symlink())
    else:
        return
    for out in outputs:
        proof = out / proof_name
        lock = out / lock_name
        if not out.is_dir() or not (lock.is_file() or proof.is_file()):
            continue
        with file_lock(lock):
            if selected is not None:
                invalidate_test(proof)
            else:
                try:
                    anchor = _attempt_path(proof)
                    state = anchor if anchor.is_file() else proof
                    matches = json.loads(state.read_bytes()).get("owner") == str(owner.resolve())
                except (OSError, ValueError, AttributeError):
                    matches = False
                if matches:
                    invalidate_test(proof)
