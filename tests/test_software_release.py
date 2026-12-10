"""A candidate binds independent product, SDK and execution identities."""
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest import mock

from tools.release_layout import Layout, build_sdk, summaries, unpack_sdk
from tools.software_release import verify

ROOT = Path(__file__).resolve().parents[1]


class ReleaseTests(unittest.TestCase):
    def test_platform_and_product_versions_evolve_independently(self):
        source = {"VERSION": b"4.2.1\n", "examples/robot/product.json": b'{"id":"robot-lab","version":"1.6.0"}'}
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
        with tempfile.TemporaryDirectory() as work, mock.patch("tools.software_release.Source") as source, \
                mock.patch("tools.software_release.run") as run:
            source.return_value.layout = Layout("4.2.1", "robot", "1.2.3")
            with self.assertRaisesRegex(ValueError, "asset set"):
                verify("HEAD", Path(work))
            run.assert_not_called()

    def test_standalone_archive_bytes_are_reproducible_and_paths_are_relative(self):
        source = {"sdk/include/frame.h": b"contract", "VERSION": b"4.2.1"}
        archive = build_sdk(source.__getitem__, sorted(source), "xplat-sdk-4.2.1", 17)
        self.assertEqual(archive, build_sdk(source.__getitem__, sorted(source), "xplat-sdk-4.2.1", 17))
        self.assertEqual(unpack_sdk(archive, "xplat-sdk-4.2.1"), source)

    def test_execution_level_and_record_digest_are_bound_without_upgrading_to_hardware(self):
        revision = "a" * 40
        receipt = "b" * 64
        matrix = {"targets": {"board": {"execution": "model", "board": "fixture", "revision": "A", "image": "app",
                                        "artifact_sha256": {"test-result.json": receipt}}}}
        reports = {"board": {"level": "model", "model": "test CPU"}}
        args = ("4.2.1", revision, matrix, reports, {"passed": True, "files": ["measured"]}, {}, {})
        support, qualification = summaries(*args)
        self.assertEqual(support["targets"][0]["receipt_sha256"], receipt)
        self.assertEqual(support["targets"][0]["support_level"], "S2")
        self.assertEqual(qualification["source_revision"], revision)
        self.assertEqual(qualification["physical_hil"], "BLOCKED")
        reports["board"]["level"] = "physical"
        with self.assertRaisesRegex(ValueError, "execution level"):
            summaries(*args)
