"""Archive and two-workspace identity gates specific to the ESP technical supplement."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from engineering.release.esp_consumers import normalized_map, runtime_marker
from engineering.release.esp_matrix import check_flash_settings
from engineering.release.esp_delivery import (
    archive, check_attempts, check_shared_image, cold_builds, distinct_outputs, firmware_members, read_zip, sha, targets,
)


class ESPDelivery(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name)

    def test_product_matches_the_complete_shared_image_inventory(self):
        for name in ("gateway-app", "linux-observer"):
            image = {"platform.lock": "control", "resources.json": "original", "manifest.json": "reviewed"}
            check_shared_image(name, image, dict(image))
            for drift in (None, {"manifest.json": "reviewed"}, dict(image, extra="new"),
                          {**image, "resources.json": "stale"}):
                with self.assertRaisesRegex(ValueError, "product and shared matrix differ"):
                    check_shared_image(name, image, drift)

    def test_identical_root_is_not_a_second_build(self):
        with self.assertRaisesRegex(ValueError, "independent directories"):
            cold_builds(None, self.base, self.base)
        self.assertEqual(len(list(targets("family"))), 9)
        self.assertEqual(len(list(targets("gateway"))), 10)
        self.assertEqual(sum(level == "model" for _, level, _ in targets("family")), 3)

    def test_independent_builds_reject_relinked_outputs_even_without_a_model(self):
        target = "esp32p4-idf"
        roots = [self.base / side for side in ("A", "B")]
        images = []
        for root in roots:
            image = root / target / "generations/image"
            image.mkdir(parents=True)
            (root / target / "current").symlink_to(image)
            (image / "app.elf").write_bytes(b"same content")
            images.append(image)
        distinct_outputs(*roots, target, ["app.elf"])
        (images[1] / "app.bin").hardlink_to(images[0] / "app.elf")
        (images[0] / "app.bin").hardlink_to(images[0] / "app.elf")
        with self.assertRaisesRegex(ValueError, "shared artifact"):
            distinct_outputs(*roots, target, ["app.elf", "app.bin"])
        alias = self.base / "other"
        alias.mkdir()
        (alias / target).symlink_to(roots[0] / target)
        with self.assertRaisesRegex(ValueError, "outside independent build"):
            distinct_outputs(roots[0], alias, target, ["app.elf"])

    def test_cold_receipts_cover_every_compilation_and_model_run(self):
        source = {"project": "family"}
        images = {t: {"files": {"manifest.json": t}} for t, _, _ in targets("family")}
        matrix = dict(source=source, images=images)

        def ledger(side):
            rows = {}
            for i, (target, level, _) in enumerate(targets("family")):
                operation = f"{side * 100 + i:032x}"
                rows[target] = dict(operation=operation, action="test" if level == "model" else "build",
                                    elapsed_ns=1, log_sha256="a" * 64, manifest=target,
                                    attempt=operation if level == "model" else None)
            return dict(checkout=str(side) * 64, source=source, builds=rows)
        check_attempts(matrix, [ledger(1), ledger(2)])
        for target in images:
            a, b = ledger(1), ledger(2)
            b["builds"][target] = a["builds"][target]
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "wrong build operation"):
                check_attempts(matrix, [a, b])
        a, b = ledger(1), ledger(2)
        b["builds"]["esp32-idf"]["attempt"] = a["builds"]["esp32-idf"]["attempt"]
        with self.assertRaisesRegex(ValueError, "repeated execution"):
            check_attempts(matrix, [a, b])

    def test_delivery_rejects_an_inconsistent_spi_plan_or_disabled_gateway_rollback(self):
        config = {"ESPTOOLPY_FLASHMODE": '"dio"', "ESPTOOLPY_FLASHFREQ": '"80m"', "ESPTOOLPY_FLASHSIZE": '"4MB"'}
        flash = {"chip": "esp32c3", "flash_settings": {"flash_mode": "dio", "flash_freq": "80m", "flash_size": "4MB"}}
        with self.assertRaisesRegex(ValueError, "rollback"):
            check_flash_settings(config, flash, None, "robot.esp")
        for field, value in (("flash_mode", "qio"), ("flash_freq", "40m"), ("flash_size", "2MB")):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "SPI settings"):
                altered = {**flash, "flash_settings": {**flash["flash_settings"], field: value}}
                check_flash_settings(config, altered, None, "robot.esp")

    def test_component_maps_only_normalize_local_roots(self):
        for side in ("A", "B"):
            root = self.base / side
            build = root / "build"
            build.mkdir(parents=True)
            (build / "project_description.json").write_text('{"idf_path":"/opt/sdk/esp-idf"}')
            (build / "xplat_consumer.map").write_text(f"{root}/build/one.o /opt/sdk/tool/lib.a xplat_link_init")
        expected = normalized_map(self.base / "A")
        self.assertEqual(expected, normalized_map(self.base / "B"))
        changed = self.base / "B/build/xplat_consumer.map"
        changed.write_text(changed.read_text().replace("xplat_link_init", "different"))
        self.assertNotEqual(expected, normalized_map(self.base / "B"))

    def test_runtime_preserves_independent_watermarks_but_rejects_leaks(self):
        def capture(remaining, minimum):
            line = f"XPLAT PASS runtime cores=2 min_free_stack_bytes=3248 min_heap={minimum} reuses=32 "
            return {"observations": [{"console": line + f"heap_before=2000 heap_after={remaining}"}]}
        self.assertEqual(runtime_marker(capture(2000, 1000), 2), runtime_marker(capture(2000, 984), 2))
        for report in (capture(1999, 1000), capture(2000, 0)):
            with self.assertRaisesRegex(ValueError, "lifecycle"):
                runtime_marker(report, 2)

    def test_stable_archive_and_drift(self):
        image = self.base / "example/current"
        image.mkdir(parents=True)
        file = image / "input"
        file.write_bytes(b"known")
        record = {"images": {"example": {"files": {"input": sha(file.read_bytes())}}}}
        results = firmware_members(self.base, record)
        for name in ("a", "b"):
            archive(self.base / name, results)
        self.assertEqual((self.base / "a").read_bytes(), (self.base / "b").read_bytes())
        self.assertEqual(read_zip((self.base / "a").read_bytes()), {"example/input": b"known"})
        file.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "changed after measurement"):
            firmware_members(self.base, record)
        with self.assertRaisesRegex(ValueError, "unsafe relative filename"):
            archive(self.base / "c", {"../outside": b"test"})
