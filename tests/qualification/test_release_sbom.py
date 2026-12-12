"""The release SBOM distinguishes installed inputs from code linked into images."""
import hashlib
import io
from pathlib import Path
import stat
import tempfile
import unittest

from engineering.release.release_layout import Layout
from zipfile import ZipFile, ZipInfo

from engineering.release import release_sbom as sbom


class InventoryTests(unittest.TestCase):
    def test_write_inside_asset_directory_and_preserve_report_when_input_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            assets = Path(temp)
            (assets / "firmware").write_bytes(b"image")
            output = assets / "report.spdx.json"
            sbom.publish(output, b"first", assets, {"firmware"}, {"firmware": b"image"})
            self.assertEqual(output.read_bytes(), b"first")
            (assets / "firmware").write_bytes(b"replaced")
            with self.assertRaisesRegex(ValueError, "asset changed"):
                sbom.publish(output, b"second", assets, {"firmware", "report.spdx.json"}, {"firmware": b"image"})
            self.assertEqual(output.read_bytes(), b"first")

    def test_bad_archive_members_are_rejected_without_extraction(self):
        plain = io.BytesIO()
        with ZipFile(plain, "w") as archive:
            archive.writestr("../outside", b"data")
        with self.assertRaisesRegex(ValueError, "unsafe"):
            sbom.read_zip(plain.getvalue())
        symlink = io.BytesIO()
        info = ZipInfo("payload")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        with ZipFile(symlink, "w") as archive:
            archive.writestr(info, "../outside")
        with self.assertRaisesRegex(ValueError, "unexpected ZIP member"):
            sbom.read_zip(symlink.getvalue())

    def test_sdcc_unknown_linked_object_rejected_by_notices(self):
        root = Path(__file__).resolve().parents[2]
        class Source:
            def blob(self, name):
                return (root / name).read_bytes()
        src = Source()
        notice = sbom.json_data(src.blob("licenses/SDCC-MCS51-runtime.json"))
        probe = notice["versions"][0]
        libraries = {"version": probe["version"], "helpers": {}, "libraries": probe["libraries"]}
        with self.assertRaisesRegex(ValueError, "linked SDCC runtime objects"):
            sbom.linked_inputs(src, sbom.Inventory(), "image", {"tools": libraries},
                               "sdcc-lib/mcs51.lib           [ unknown.rel ]\n")

    def test_archive_on_linker_command_line_is_only_a_build_input_until_selected(self):
        inv = sbom.Inventory()
        inv.file("verification/licenses/GPL-3.txt", b"GPL", "proof")
        inv.file("verification/licenses/GCC-runtime-exception.txt", b"exception", "proof")
        source = {"gcc": {"version": "gcc-test", "sha256": "a" * 64}, "compiler_target": "arm-none-eabi",
                  "runtime_files": {"libgcc.a": "b" * 64}}
        archive = sbom.identifier("Runtime", "libgcc.a" + "b" * 64)
        sbom.linked_inputs(None, inv, "bare", {"tools": source}, "LOAD /opt/libgcc.a\n")
        sbom.linked_inputs(None, inv, "uses-div", {"tools": source},
                           "LOAD /opt/libgcc.a\n .text /opt/libgcc.a(_udivsi3.o)\n")
        self.assertIn((archive, "BUILD_DEPENDENCY_OF", "bare"), inv.relations)
        self.assertNotIn(("bare", "STATIC_LINK", archive), inv.relations)
        self.assertIn(("uses-div", "STATIC_LINK", archive), inv.relations)

    def test_native_sdk_and_python_inputs_are_build_dependencies_of_target_evidence(self):
        inv = sbom.Inventory()
        proof = inv.pkg("Asset", "verification.zip", "Verification ZIP", "0.4.1")
        packages = [{"distribution": "PyYAML", "version": "6.0.4", "sha256": "a" * 64}]
        records = {name: name.encode() for name in sbom.RECORDS}
        lock = {"tools": {"sdk": {"commit": "c" * 40},
                          "python_distributions": packages,
                          "python_packages_sha256": sbom.sha(sbom.encoded([("PyYAML", "6.0.4")]))}}
        sbom.native_dependencies(inv, proof, "esp32s3-idf", "b" * 40, records, lock)
        installed, = [p for p in inv.packages.values() if p["name"] == "pyyaml"]
        sdk, = [p for p in inv.packages.values() if p["name"] == "ESP-IDF"]
        target, = [p for p in inv.packages.values() if p["name"] == "esp32s3-idf execution records"]
        self.assertEqual(installed["checksums"][0]["checksumValue"], "a" * 64)
        self.assertEqual(installed["externalRefs"][0]["referenceLocator"], "pkg:pypi/pyyaml@6.0.4")
        self.assertEqual(sdk["versionInfo"], "c" * 40)
        self.assertEqual(sdk["downloadLocation"], "git+https://github.com/espressif/esp-idf.git@" + "c" * 40)
        self.assertIn((sdk["SPDXID"], "BUILD_DEPENDENCY_OF", target["SPDXID"]), inv.relations)
        self.assertNotIn((proof, "CONTAINS", sdk["SPDXID"]), inv.relations)
        self.assertIn((installed["SPDXID"], "BUILD_DEPENDENCY_OF", target["SPDXID"]), inv.relations)
        self.assertIn((proof, "CONTAINS", target["SPDXID"]), inv.relations)
        self.assertNotIn((proof, "CONTAINS", installed["SPDXID"]), inv.relations)
        packages[0]["version"] = "6.0.3"
        with self.assertRaisesRegex(ValueError, "installed Python package inventory"):
            sbom.native_dependencies(inv, proof, "esp32s3-idf", "b" * 40, records, lock)

    def test_analyzed_file_group_has_spdx_verification_code(self):
        class Source:
            epoch = 0
            layout = Layout("1.0.0", "robot", "1.0.0")
        inv = sbom.Inventory()
        asset = inv.pkg("Asset", "firmware", "Firmware files", "1")
        inv.file("one.bin", b"one", asset)
        inv.file("two.bin", b"two", asset)
        result = sbom.json_data(inv.document(Source()))
        package, = result["packages"]
        sums = sorted(hashlib.sha1(x).hexdigest() for x in (b"one", b"two"))
        self.assertTrue(package["filesAnalyzed"])
        self.assertEqual(package["packageVerificationCode"]["packageVerificationCodeValue"],
                         hashlib.sha1("".join(sums).encode()).hexdigest())
