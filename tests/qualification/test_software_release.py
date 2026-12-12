"""A candidate binds independent product, SDK and execution identities."""
from hashlib import sha256
import io
import json
import subprocess
import sys
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest import mock

from engineering.release.c_sdk import write_archive
from engineering.release.release_checks import REQUIRED_JOBS, latest, require_main_rules, required_checks
from engineering.release.release_matrix import _write_native_receipt, encoded, validate_native_records
from engineering.release.release_layout import Layout, build_sdk, summaries, unpack_sdk
from engineering.release.software_release import verify

ROOT = Path(__file__).resolve().parents[2]


class ReleaseTests(unittest.TestCase):
    def test_release_entry_is_callable_from_a_clean_interpreter(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            process = subprocess.run([sys.executable, "-I", ROOT / "engineering/release/software_release.py", "--help"],
                                     cwd=elsewhere, capture_output=True, text=True)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("--native-evidence", process.stdout)

    def test_platform_and_product_versions_evolve_independently(self):
        source = {"VERSION": b"4.2.1\n", "products/robot-lab/product.json": b'{"id":"robot-lab","version":"1.6.0"}'}
        layout = Layout.read(source.__getitem__)
        self.assertEqual(layout.product, "robot-lab-1.6.0.zip")
        self.assertEqual(layout.wheel, "xplat_engine-4.2.1-py3-none-any.whl")
        self.assertEqual(layout.sdk, "xplat-sdk-4.2.1.tar.gz")
        self.assertEqual(layout.notes, "docs/releases/4.2.1.md")
        source["VERSION"] = b"../../4.2.1\n"
        with self.assertRaisesRegex(ValueError, "version"):
            Layout.read(source.__getitem__)

    def test_c_sdk_rejects_links_or_files_in_another_root(self):
        for name, kind in (("xplat-sdk-1/escape", tarfile.SYMTYPE), ("outside/payload", tarfile.REGTYPE)):
            with self.subTest(name=name), io.BytesIO() as buf:
                with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                    entry = tarfile.TarInfo(name)
                    entry.type = kind
                    tar.addfile(entry)
                with self.assertRaisesRegex(ValueError, "SDK archive"):
                    unpack_sdk(buf.getvalue(), "xplat-sdk-1")

    def test_missing_checksum_manifest_fails_before_promotion(self):
        with tempfile.TemporaryDirectory() as work, mock.patch("engineering.release.software_release.Source") as source, \
                mock.patch("engineering.release.software_release.run") as run:
            source.return_value.layout = Layout("4.2.1", "robot", "1.2.3")
            with self.assertRaisesRegex(ValueError, "asset set"):
                verify("HEAD", Path(work))
            run.assert_not_called()

    def test_standalone_archive_bytes_are_reproducible_and_paths_are_relative(self):
        source = {"platform/sdk/include/frame.h": b"contract", "VERSION": b"4.2.1"}
        archive = build_sdk(source.__getitem__, {name: name for name in source}, "xplat-sdk-4.2.1", 17)
        self.assertEqual(archive, build_sdk(source.__getitem__, {name: name for name in source}, "xplat-sdk-4.2.1", 17))
        self.assertEqual(unpack_sdk(archive, "xplat-sdk-4.2.1"), source)

    def test_sdk_archive_destination_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            destination = folder / "sdk.tar.gz"
            write_archive(destination, b"first archive")
            with self.assertRaises(FileExistsError):
                write_archive(destination, b"later archive")
            self.assertEqual(destination.read_bytes(), b"first archive")
            self.assertEqual(list(folder.iterdir()), [destination])

    def test_execution_level_and_record_digest_are_bound_without_upgrading_to_hardware(self):
        revision = "a" * 40
        receipt = "b" * 64
        matrix = {"targets": {"board": {"execution": "model", "board": "fixture", "revision": "A", "image": "app",
                                        "artifact_sha256": {"test-result.json": receipt}}}}
        reports = {"board": {"observation": {"level": "model", "model": "test CPU", "exit_code": 0,
                                             "observed": "expected response"},
                             "plan": {"abi": {"c_byte_bits": 8}, "domain": "bare", "profile": "tiny",
                                      "build": {"backend": "gnu"}, "test": {"executor": "fixture"}},
                             "resources": {"flash_bytes": 987}, "tools": {"gcc": {"version": "test GCC"}}}}
        args = ("4.2.1", revision, matrix, reports, {"passed": True, "files": ["measured"]}, {}, {})
        support, qualification = summaries(*args)
        self.assertEqual(support["targets"][0]["receipt_sha256"], receipt)
        self.assertEqual(support["targets"][0]["support_level"], "S2")
        self.assertEqual(qualification["source_revision"], revision)
        self.assertEqual(qualification["physical_hil"], "BLOCKED")
        self.assertEqual(support["targets"][0]["compiler"], "test GCC")
        self.assertEqual(support["targets"][0]["resources"], {"flash_bytes": 987})
        reports["board"]["observation"]["level"] = "physical"
        with self.assertRaisesRegex(ValueError, "execution level"):
            summaries(*args)
        reports["board"]["observation"] = {"level": "model", "model": "test CPU", "exit_code": 0}
        with self.assertRaisesRegex(ValueError, "no test observation"):
            summaries(*args)

    def test_governance_public_entry_can_delegate_to_verify_without_recursion(self):
        layout = Layout("4.2.1", "robot", "1.2.3")
        with (tempfile.TemporaryDirectory() as work,
              mock.patch("engineering.release.software_release.Source") as source,
              mock.patch("engineering.release.software_release.generate") as generate,
              mock.patch("engineering.release.software_release.run") as invoke,
              mock.patch("engineering.governance.governance.check") as check,
              mock.patch("engineering.governance.governance.verify_assets") as verify_assets):
            assets = Path(work)
            for name in layout.published:
                (assets / name).write_bytes(b"verified")
            source.return_value.layout = layout
            source.return_value.commit = "a" * 40
            generate.side_effect = lambda revision, directory, dest: dest.write_bytes(b"verified")
            verify("HEAD", assets)
            check.assert_called_once_with(ROOT, "a" * 40, "release")
            verify_assets.assert_called_once_with(assets, {"version": "4.2.1"}, "a" * 40)
            invoke.assert_not_called()

    def test_live_merge_rules_require_all_four_technical_signals(self):
        path = ROOT / "engineering/governance/main-ruleset.json"
        rules = json.loads(path.read_bytes())["rules"]
        require_main_rules(rules)
        checks = next(r for r in rules if r["type"] == "required_status_checks")
        contexts = checks["parameters"]["required_status_checks"]
        self.assertEqual(len(contexts), len(REQUIRED_JOBS))
        for jobs in REQUIRED_JOBS.values():
            self.assertEqual(sum(c["context"] in jobs and c["integration_id"] == 15368 for c in contexts), 1)
        for rule in rules:
            with self.assertRaisesRegex(ValueError, "missing effective"):
                require_main_rules([item for item in rules if item != rule])
        for key, value in (("dismiss_stale_reviews_on_push", False), ("strict_required_status_checks_policy", False),
                           ("integration_id", 0), ("context", "Software candidate authorization and sign-off")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                changed = json.loads(path.read_bytes())["rules"]
                for item in changed:
                    params = item.get("parameters", {})
                    if key in params:
                        params[key] = value
                    if key in {"integration_id", "context"} and "required_status_checks" in params:
                        params["required_status_checks"][0][key] = value
                require_main_rules(changed)

    def test_staging_requires_latest_successful_main_push_for_each_workflow(self):
        repo, rev = "X-Gen-Lab/xplat", "1" * 40
        first = {"id": 50, "run_number": 9, "run_attempt": 1, "status": "completed", "conclusion": "success",
                 "repository": {"full_name": repo}, "head_repository": {"full_name": repo}, "head_sha": rev,
                 "path": ".github/workflows/ci.yml", "head_branch": "main", "event": "push"}
        response = lambda *runs: {"total_count": len(runs), "workflow_runs": list(runs)}
        self.assertEqual(latest("ci.yml", repo, rev, response(first)), 50)
        for change in ({"run_attempt": 2, "conclusion": "failure"}, {"run_number": 10, "status": "in_progress"},
                       {"head_sha": "2" * 40}, {"head_branch": "development"}, {"event": "pull_request"},
                       {"path": ".github/workflows/different.yml"}, {"head_repository": {"full_name": "other/fork"}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                latest("ci.yml", repo, rev, response(first, dict(first, **change)))
        with self.assertRaisesRegex(ValueError, "missing"):
            latest("ci.yml", repo, rev, response())

    def test_successful_workflow_needs_actual_required_job_results(self):
        repo, rev = "X-Gen-Lab/xplat", "1" * 40
        run = {"id": 50, "run_number": 9, "run_attempt": 2, "status": "completed", "conclusion": "success",
               "repository": {"full_name": repo}, "head_repository": {"full_name": repo}, "head_sha": rev,
               "path": ".github/workflows/ci.yml", "head_branch": "main", "event": "push"}
        job = {"name": "Host contracts and product package", "status": "completed", "conclusion": "success",
               "head_sha": rev, "run_id": 50}
        for rows in ([], [dict(job, conclusion="skipped")], [dict(job, head_sha="2" * 40)],
                     [dict(job, run_id=49)], [job, job]):
            def api(arguments, *, text):
                endpoint = arguments[4]
                if endpoint.endswith("/jobs"):
                    return json.dumps({"total_count": len(rows), "jobs": rows})
                workflow = endpoint.split("/")[-2]
                return json.dumps({"total_count": 1, "workflow_runs": [dict(run, path=".github/workflows/" + workflow)]})

            with self.subTest(jobs=rows), mock.patch("engineering.release.release_checks.subprocess.check_output",
                                                     side_effect=api) as request:
                with self.assertRaisesRegex(ValueError, "ci.yml.*job"):
                    required_checks(repo, rev)
                self.assertTrue(request.call_args.args[0][4].endswith("actions/runs/50/jobs"))

    def test_partial_native_receipt_can_be_retried_at_the_same_destination(self):
        with tempfile.TemporaryDirectory() as work:
            current = Path(work) / "native"
            dest = Path(work) / "receipt"
            current.mkdir()
            target = "zephyr-native"
            registered = json.loads((ROOT / "platform/targets/zephyr-native.json").read_bytes())
            plan = {"target": target, "inputs": {}, "test": registered["test"],
                    "build": {"backend": "native", "config": registered["config"]},
                    **{k: registered[k] for k in ("board", "revision", "image")}}
            ir = encoded(plan)
            lock = {"plan_sha256": sha256(ir).hexdigest(), "inputs": {},
                    "tools": {"sdk": {"commit": registered["config"]["sdk_commit"]}}}
            test = {"level": "model", "model": "zephyr-native-sim", "exit_code": 0,
                    "observed": registered["test"]["success_line"]}
            image = {"app.elf": b"fixture", "link.map": b"map", "composition.json": ir,
                     "build-ir.json": ir, "platform.lock": encoded(lock), "test-result.json": encoded(test),
                     "resources.json": encoded({"scope": "Zephyr native-sim process"})}
            files = {name: sha256(raw).hexdigest() for name, raw in image.items()}
            image["manifest.json"] = encoded({"format": "xplat-build-image-v2", "files": files})
            for name, data in image.items():
                if name != "resources.json":
                    (current / name).write_bytes(data)
            with self.assertRaises((ValueError, FileNotFoundError)):
                _write_native_receipt(target, current, dest, "a" * 40)
            self.assertFalse(dest.exists())
            (current / "resources.json").write_bytes(image["resources.json"])
            with mock.patch("engineering.release.release_matrix.source_blob", side_effect=lambda rev, name: (ROOT / name).read_bytes()):
                _write_native_receipt(target, current, dest, "a" * 40)
            row = json.loads((dest / "receipt.json").read_bytes())
            self.assertEqual(row["source_revision"], "a" * 40)
            records = {p.name: p.read_bytes() for p in dest.iterdir() if p.name != "receipt.json"}
            source = lambda name: (ROOT / name).read_bytes()
            with self.assertRaisesRegex(ValueError, "native registration differs"):
                validate_native_records(target, dict(row, board="other"), records, "a" * 40, source)
            for change in ({"observed": "booting"}, {"exit_code": False}, {"passed": False}):
                with self.subTest(change=change):
                    records["test-result.json"] = encoded(test | change)
                    files["test-result.json"] = sha256(records["test-result.json"]).hexdigest()
                    manifest = encoded({"format": "xplat-build-image-v2", "files": files})
                    row["artifact_sha256"] = files | {"manifest.json": sha256(manifest).hexdigest()}
                    with self.assertRaisesRegex(ValueError, "observation|unsuccessful"):
                        validate_native_records(target, row, records, "a" * 40, source)
