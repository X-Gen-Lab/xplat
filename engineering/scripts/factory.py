#!/usr/bin/env python3
"""SQLite manufacturing work orders and an isolated directory-backed station model."""
import argparse
import binascii
from contextlib import closing
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import uuid
import zipfile

if not __package__:
    checkout = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(checkout), str(checkout / "host/src")]

from engineering.history.product import ROOT, package


ATOMIC_RUN = "atomically admitted at "


SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS orders (
 id TEXT PRIMARY KEY, batch TEXT NOT NULL, target TEXT NOT NULL,
 board TEXT NOT NULL, revision TEXT NOT NULL, package_sha TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS images (
 order_id TEXT REFERENCES orders(id), role TEXT NOT NULL, sha TEXT NOT NULL,
 data BLOB NOT NULL, PRIMARY KEY(order_id,role));
CREATE TABLE IF NOT EXISTS units (
 serial TEXT PRIMARY KEY, device_id TEXT NOT NULL UNIQUE, directory TEXT NOT NULL UNIQUE,
 order_id TEXT NOT NULL REFERENCES orders(id), stage TEXT NOT NULL, failed INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS originals (
 serial TEXT REFERENCES units(serial), role TEXT NOT NULL, data BLOB,
 PRIMARY KEY(serial,role));
CREATE TABLE IF NOT EXISTS refusals (
 id INTEGER PRIMARY KEY, order_id TEXT NOT NULL, serial TEXT NOT NULL,
 reason TEXT NOT NULL, utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, serial TEXT NOT NULL REFERENCES units(serial),
 event TEXT NOT NULL, detail TEXT NOT NULL, utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
PRAGMA user_version=1;
COMMIT;
"""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def label(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value),
            "invalid work order, target or identity label")
    return value


def sha(data):
    return hashlib.sha256(data).hexdigest()


def current_schema(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


def work_order(db, args):
    for value in (args.order, args.batch, args.target):
        label(value)
    # Import the existing product validator and freeze the validated bytes in the order.
    with tempfile.TemporaryDirectory() as temp:
        archive = Path(temp) / "reference.zip"
        fingerprint = package(args.manifest, ROOT, archive)
        with zipfile.ZipFile(archive) as content:
            nodes = json.loads(content.read("product.json"))["targets"]
            target = next((t for t in nodes if t["id"] == args.target), None)
            require(target is not None, "target missing from product")
            images = [(label(i["role"]), i["sha256"], content.read(i["file"])) for i in target["images"]]
    spec = (args.order, args.batch, args.target, target["board"], target["revision"], fingerprint)
    db.executescript(SCHEMA)
    with db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT * FROM orders WHERE id=?", (args.order,)).fetchone()
        if prior is None:
            db.execute("INSERT INTO orders VALUES(?,?,?,?,?,?)", spec)
            db.executemany("INSERT INTO images VALUES(?,?,?,?)",
                           [(args.order, role, digest, data) for role, digest, data in images])
        else:
            require(tuple(prior) == spec, "existing work order is immutable")
    return {"kind": "directory-model", "order": args.order, "batch": args.batch, "package_sha256": fingerprint}


def atomic_bytes(path, data):
    # Publish only fully written bytes, including for power loss immediately after rename.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        pending = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            pending.unlink(missing_ok=True)
            raise
    try:
        os.replace(pending, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        pending.unlink(missing_ok=True)


def init_device(args):
    identity = {"kind": "xplat-directory-station-v1", "device_id": uuid.uuid4().hex,
                "board": label(args.board), "revision": label(args.revision)}
    args.device.mkdir(mode=0o700)
    atomic_bytes(args.device / "loopback-mode", b"connected")
    atomic_bytes(args.device / "identity.json", json.dumps(identity).encode())
    return identity


def read_local(path):
    require(path.is_file() and not path.is_symlink(), "missing or invalid station model file")
    return path.read_bytes()


def add_event(db, serial, event, detail=""):
    db.execute("INSERT INTO events(serial,event,detail) VALUES(?,?,?)", (serial, event, detail))


def reserve(db, args, identity, directory):
    with db:
        db.execute("BEGIN IMMEDIATE")
        order = db.execute("SELECT * FROM orders WHERE id=?", (args.order,)).fetchone()
        require(order is not None, "unknown work order")
        require((order["board"], order["revision"]) == (identity["board"], identity["revision"]),
                "work order target and connected board/revision differ")
        serial = label(args.serial)
        uid = identity["device_id"]
        # A new serial, a cloned device ID and a renamed order all have distinct outcomes.
        matches = db.execute("SELECT * FROM units WHERE serial=? OR device_id=? OR directory=?",
                             (serial, uid, directory)).fetchall()
        stage = "reserved"
        if not matches:
            db.execute("INSERT INTO units VALUES(?,?,?,?,'reserved',0)", (serial, uid, directory, args.order))
            for image in db.execute("SELECT role FROM images WHERE order_id=?", (args.order,)):
                role = label(image["role"])
                previous = Path(directory) / ("fw-" + role + ".bin")
                data = read_local(previous) if previous.exists() or previous.is_symlink() else None
                db.execute("INSERT INTO originals VALUES(?,?,?)", (serial, role, data))
            add_event(db, serial, "reserved", "saved pre-job image state")
        else:
            u = matches[0]
            require(len(matches) == 1 and (u["serial"], u["device_id"], u["directory"], u["order_id"]) ==
                    (serial, uid, directory, args.order), "identity already bound to a different unit, location or order")
            stage = u["stage"]
            require(stage != "rolling_back", "interrupted rollback must finish before retry")
            if u["failed"] or u["stage"] == "rolled_back":
                require(args.retry, "failed operation requires explicit --retry")
                db.execute("UPDATE units SET stage='reserved', failed=0 WHERE serial=?", (serial,))
                add_event(db, serial, "retry", "reprogram original immutable payload")
                stage = "reserved"
            elif stage == "reserved":
                last = db.execute("SELECT event FROM events WHERE serial=? ORDER BY id DESC LIMIT 1",
                                  (serial,)).fetchone()
                if last is not None and last["event"] in ("reserved", "retry"):
                    # Old schema-v1 writers could exit after a committed admission without a run event.
                    add_event(db, serial, "legacy_attempt_gap", "previous admission found without its run marker")
        if stage != "passed":
            add_event(db, serial, "run", ATOMIC_RUN + stage)
    return stage


def advance(db, serial, stage, detail=""):
    with db:
        db.execute("UPDATE units SET stage=?,failed=0 WHERE serial=?", (stage, serial))
        add_event(db, serial, stage, detail)


def readback(directory, images):
    for image in images:
        path = directory / ("fw-" + image["role"] + ".bin")
        require(path.is_file() and not path.is_symlink() and sha(read_local(path)) == image["sha"],
                "readback digest mismatch: " + image["role"])


def functional_probe(directory):
    # A virtual transport answers one valid CRC vector and drops a corrupt one.
    mode = read_local(directory / "loopback-mode").strip()
    require(mode in (b"connected", b"disconnected"), "invalid functional loopback mode")
    good = bytes.fromhex("7e 03 61 62 63 82 ca 7e")
    bad = bytes.fromhex("7e 03 61 62 63 82 cb 7e")
    for frame, expected in ((bad, b""), (good, good)):
        atomic_bytes(directory / "probe-tx.bin", frame)
        request = read_local(directory / "probe-tx.bin")
        valid = binascii.crc_hqx(request[1:-3], 0xffff) == int.from_bytes(request[-3:-1], "big")
        atomic_bytes(directory / "probe-rx.bin", request if mode == b"connected" and valid else b"")
        require(read_local(directory / "probe-rx.bin") == expected, "functional model response mismatch")


def trace(db, serial):
    u = db.execute("""SELECT u.serial,u.device_id,u.order_id,u.stage,u.failed,o.batch,o.target,
                      o.board,o.revision,o.package_sha FROM units u JOIN orders o ON o.id=u.order_id
                      WHERE u.serial=?""", (serial,)).fetchone()
    require(u is not None, "unknown serial")
    result = dict(u)
    result["outcome"] = "failed" if u["failed"] else u["stage"]
    result.update(kind="directory-model", failed=bool(u["failed"]),
                  images=dict(db.execute("SELECT role,sha FROM images WHERE order_id=? ORDER BY role", (u["order_id"],))),
                  events=[dict(e) for e in db.execute("SELECT id,utc,event,detail FROM events WHERE serial=? ORDER BY id",
                                                       (serial,))])
    return result


def rollback(db, args, identity, directory):
    unit = db.execute("SELECT * FROM units WHERE serial=?", (args.serial,)).fetchone()
    require(unit is not None and (unit["directory"], unit["device_id"], unit["order_id"]) ==
            (str(directory), identity["device_id"], args.order), "rollback identity mismatch")
    order = db.execute("SELECT board,revision FROM orders WHERE id=?", (args.order,)).fetchone()
    require(tuple(order) == (identity["board"], identity["revision"]), "rollback target mismatch")
    if unit["stage"] == "rolled_back":
        return trace(db, args.serial)
    require(unit["stage"] != "passed" or unit["failed"], "passed order cannot be rolled back")
    if unit["stage"] != "rolling_back":
        advance(db, args.serial, "rolling_back", "restore pre-job image state")
    for index, row in enumerate(db.execute("SELECT role,data FROM originals WHERE serial=? ORDER BY role", (args.serial,))):
        path = directory / ("fw-" + label(row["role"]) + ".bin")
        if row["data"] is None:
            path.unlink(missing_ok=True)
            require(not path.exists(), "rollback erase mismatch")
        else:
            atomic_bytes(path, row["data"])
            require(read_local(path) == row["data"], "rollback readback mismatch")
        if index == 0 and args.power_cut == "during-rollback":
            os._exit(75)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    advance(db, args.serial, "rolled_back")
    return trace(db, args.serial)


def process(db, args, directory):
    identity = json.loads(read_local(directory / "identity.json"))
    require(isinstance(identity, dict) and identity.get("kind") == "xplat-directory-station-v1"
            and isinstance(identity.get("device_id"), str) and re.fullmatch("[0-9a-f]{32}", identity["device_id"]),
            "expected an initialized directory-model device")
    if args.command == "rollback":
        return rollback(db, args, identity, directory)
    try:
        stage = reserve(db, args, identity, str(directory))
    except ValueError as error:
        with db:
            db.execute("INSERT INTO refusals(order_id,serial,reason) VALUES(?,?,?)",
                       (args.order, args.serial, str(error)))
        raise
    if stage != "passed" and args.power_cut == "after-reservation":
        os._exit(75)
    images = db.execute("SELECT role,sha,data FROM images WHERE order_id=? ORDER BY role", (args.order,)).fetchall()
    try:
        require(images and all(sha(i["data"]) == i["sha"] for i in images), "order image snapshot digest mismatch")
        if stage == "reserved":
            for index, image in enumerate(images):
                atomic_bytes(directory / ("fw-" + label(image["role"]) + ".bin"), image["data"])
                if index == 0 and args.power_cut == "after-first-write":
                    os._exit(75)
            advance(db, args.serial, "written")
            stage = "written"
        readback(directory, images)
        if args.power_cut == "after-readback":
            os._exit(75)
        if stage == "written":
            advance(db, args.serial, "verified", "every role matched its frozen SHA-256")
        if stage != "passed":
            functional_probe(directory)
            advance(db, args.serial, "passed", "virtual CRC rejection and valid echo")
    except (OSError, ValueError) as error:
        with db:
            db.execute("UPDATE units SET failed=1 WHERE serial=?", (args.serial,))
            add_event(db, args.serial, "failed", str(error))
        raise
    return trace(db, args.serial)


def elapsed(start, end):
    if start is None or end is None:
        return None
    seconds = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
    return int(seconds) if seconds >= 0 else None


def batch_report(db, batch, minimum):
    require(minimum is None or minimum > 0, "model minimum must be positive")
    db.execute("BEGIN")  # One snapshot across orders, units, image identities and events.
    orders = {}
    for row in db.execute("SELECT * FROM orders WHERE batch=? ORDER BY id", (label(batch),)):
        order = dict(row)
        order["order_id"] = order.pop("id")
        order["images"] = {}
        order["refused_attempts"] = 0
        orders[order["order_id"]] = order
    require(orders, "unknown batch")
    for order, role, digest in db.execute("""
        SELECT i.order_id,i.role,i.sha FROM images i JOIN orders o ON o.id=i.order_id
        WHERE o.batch=? ORDER BY i.order_id,i.role""", (batch,)):
        orders[order]["images"][role] = digest
    for order, count in db.execute("""
        SELECT r.order_id,COUNT(*) FROM refusals r JOIN orders o ON o.id=r.order_id
        WHERE o.batch=? GROUP BY r.order_id""", (batch,)):
        orders[order]["refused_attempts"] = count

    units = {}
    for row in db.execute("""
        SELECT u.serial,u.order_id,u.device_id,u.stage,u.failed FROM units u
        JOIN orders o ON o.id=u.order_id WHERE o.batch=? ORDER BY u.serial""", (batch,)):
        outcome = "failed" if row["failed"] else row["stage"]
        units[row["serial"]] = {
            "serial": row["serial"], "device_id": row["device_id"], "order_id": row["order_id"],
            "stage": row["stage"], "outcome": outcome, "started_utc": None, "last_event_utc": None,
            "first_test": None, "last_pass_utc": None, "run_count": 0, "rework_attempts": 0,
            "accepted_images": orders[row["order_id"]]["images"] if outcome == "passed" else None,
        }
    first_admission_atomic = set()
    for serial, event, utc, detail in db.execute("""
        SELECT e.serial,e.event,e.utc,e.detail FROM events e JOIN units u ON u.serial=e.serial
        JOIN orders o ON o.id=u.order_id WHERE o.batch=? ORDER BY e.id""", (batch,)):
        u = units[serial]
        if event == "reserved":
            u["started_utc"] = utc
        elif event in ("run", "legacy_attempt_gap"):
            u["run_count"] += 1
            if u["run_count"] == 1 and event == "run" and detail.startswith(ATOMIC_RUN):
                first_admission_atomic.add(serial)
        elif event == "retry":
            u["rework_attempts"] += 1
        if event in ("passed", "failed") and u["first_test"] is None:
            # A resumed incomplete run can produce a measured pass, but required a second invocation.
            uninterrupted = False
            if u["run_count"] <= 1 and u["rework_attempts"] == 0:
                # A legacy pass can have the same persisted history with or without an admission-time crash.
                uninterrupted = True if serial in first_admission_atomic else None
            u["first_test"] = {"result": event, "utc": utc, "uninterrupted": uninterrupted}
        if event == "passed":
            u["last_pass_utc"] = utc
        u["last_event_utc"] = utc

    counts = dict(started_units=len(units), passed_now=0, failed_now=0, rolled_back_now=0, in_progress_now=0,
                  no_test_result_yet=0, reworked_units=0, rework_attempts=0,
                  refused_attempts=sum(o["refused_attempts"] for o in orders.values()))
    first_pass = 0
    indeterminate = 0
    for u in units.values():
        outcome = u["outcome"]
        counts[{"passed": "passed_now", "failed": "failed_now", "rolled_back": "rolled_back_now"}
               .get(outcome, "in_progress_now")] += 1
        first = u["first_test"]
        if first is None:
            counts["no_test_result_yet"] += 1
        elif first["result"] == "passed":
            if first["uninterrupted"] is None:
                indeterminate += 1
            elif first["uninterrupted"]:
                first_pass += 1
        u["minimum_resumes"] = max(0, u["run_count"] - u["rework_attempts"] - 1)
        counts["reworked_units"] += int(u["rework_attempts"] > 0)
        counts["rework_attempts"] += u["rework_attempts"]
        u["wall_seconds_to_current_pass"] = elapsed(u["started_utc"], u["last_pass_utc"]) if outcome == "passed" else None
    measured = len(units) - counts["no_test_result_yet"]
    status = "minimum_unspecified"
    if minimum is not None:
        status = "model_minimum_observed" if measured >= minimum else "insufficient"
    return {"kind": "directory-model", "batch": batch, "counts": counts,
            "first_pass_yield": {"passed_first_time": first_pass, "measured_units": measured,
                                 "ratio": first_pass / measured if measured and not indeterminate else None},
            "first_pass_yield_bounds": {"legacy_indeterminate": indeterminate,
                                        "minimum": first_pass / measured if measured else None,
                                        "maximum": (first_pass + indeterminate) / measured if measured else None},
            "sample": {"status": status, "model_min_samples": minimum, "measured_units": measured},
            "g0_thresholds": "not_verified", "production_qualification": "directory_model_only",
            "orders": list(orders.values()), "units": list(units.values())}


def execute(args):
    if args.command == "device-init":
        return init_device(args)
    mode = {"order": "rwc", "run": "rw", "rollback": "rw", "status": "ro", "refusals": "ro", "report": "ro"}[args.command]
    uri = args.db.resolve().as_uri() + "?mode=" + mode
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        version = current_schema(db)
        require(version == 1 or (version == 0 and args.command == "order"), "unsupported factory database schema")
        if args.command == "order":
            return work_order(db, args)
        if args.command == "report":
            return batch_report(db, args.batch, args.model_min_samples)
        if args.command == "status":
            db.execute("BEGIN")
            return trace(db, args.serial)
        if args.command == "refusals":
            return [dict(row) for row in db.execute(
                "SELECT id,utc,order_id,serial,reason FROM refusals WHERE order_id=? ORDER BY id", (args.order,))]
        require(args.device.is_dir() and not args.device.is_symlink(), "expected real directory-model root")
        directory = args.device.resolve(strict=True)
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            return process(db, args, directory)
        finally:
            os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    cmd = parser.add_subparsers(dest="command", required=True)
    new = cmd.add_parser("device-init")
    new.add_argument("--device", required=True, type=Path)
    new.add_argument("--board", required=True)
    new.add_argument("--revision", required=True)
    order = cmd.add_parser("order")
    order.add_argument("--order", required=True)
    order.add_argument("--batch", required=True)
    order.add_argument("--target", required=True)
    order.add_argument("--manifest", type=Path, default=ROOT / "examples/product-three-node.json")
    run = cmd.add_parser("run")
    run.add_argument("--order", required=True)
    run.add_argument("--serial", required=True)
    run.add_argument("--device", required=True, type=Path)
    run.add_argument("--retry", action="store_true")
    run.add_argument("--power-cut", choices=("after-reservation", "after-first-write", "after-readback"))
    restore = cmd.add_parser("rollback")
    restore.add_argument("--order", required=True)
    restore.add_argument("--serial", required=True)
    restore.add_argument("--device", required=True, type=Path)
    restore.add_argument("--power-cut", choices=("during-rollback",))
    report = cmd.add_parser("report", help="summarize a model batch without changing its state")
    report.add_argument("--batch", required=True)
    report.add_argument("--model-min-samples", type=int, help="planning comparison for measured units only")
    cmd.add_parser("refusals").add_argument("--order", required=True)
    cmd.add_parser("status").add_argument("--serial", required=True)
    try:
        print(json.dumps(execute(parser.parse_args()), sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, sqlite3.Error, zipfile.BadZipFile) as error:
        print("Rejected:", error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
