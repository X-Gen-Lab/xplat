import json
from pathlib import Path
import unittest

from xplat_engine.infrastructure.files import sha
from xplat_engine.verification.notices import validate_image_notices


LICENSES = Path(__file__).resolve().parents[1] / "licenses"


def notice(name):
    return (LICENSES / name).read_bytes()


class ProductNoticesTests(unittest.TestCase):
    def test_archive_identity_requires_reviewed_bytes_despite_local_name(self):
        target = LICENSES.parent / "platform/targets/g474-freertos.json"
        digest = json.loads(target.read_bytes())["archives"][0]["sha256"]
        entry = {"id": "external-copy", "file": "project/vendor/kernel.tar.gz", "sha256": digest, "members": {"tasks.c": "e" * 64}}
        plan = {"archives": [entry], "build": {"backend": "external"}}
        lock = {"tools": {}}
        files = {x: sha(notice(x)) for x in ("FreeRTOS-Kernel.txt", "FreeRTOS-Kernel-attribution.txt")}
        for supplied in ({}, dict(files, **{"FreeRTOS-Kernel.txt": sha(b"other license")})):
            with self.assertRaisesRegex(ValueError, "FreeRTOS-Kernel.txt"):
                validate_image_notices(notice, "custom", plan, lock, "", supplied)
        validate_image_notices(notice, "custom", plan, lock, "", files)
        entry["members"] = {}
        validate_image_notices(notice, "custom", plan, lock, "", {})
        entry["members"] = {"another-port.c": "f" * 64}
        with self.assertRaisesRegex(ValueError, "archive members lack reviewed notice terms: another-port.c"):
            validate_image_notices(notice, "custom", plan, lock, "", files)

    def test_linked_runtime_requires_notices_only_for_selected_inputs(self):
        plan = {"build": {"backend": "gnu"}}
        tools = {"compiler_target": "avr", "runtime_files": {"libgcc.a": "a" * 64, "crt.o": "b" * 64}}
        lock = {"tools": tools}
        validate_image_notices(notice, "avr", plan, lock, "LOAD /lib/libgcc.a\n", {})
        selected = "LOAD /lib/crt.o\n .text /lib/libgcc.a(_div.o)\n"
        with self.assertRaisesRegex(ValueError, "GCC-runtime-exception.txt, GPL-3.txt, avr-libc.txt"):
            validate_image_notices(notice, "avr", plan, lock, selected, {})
        files = {x: sha(notice(x)) for x in ("GCC-runtime-exception.txt", "GPL-3.txt", "avr-libc.txt")}
        validate_image_notices(notice, "avr", plan, lock, selected, files)

        plan = {"build": {"backend": "sdcc"}}
        record = json.loads(notice("SDCC-MCS51-runtime.json"))["versions"][0]
        lock = {"tools": {"libraries": record["libraries"]}}
        selected = "sdcc-lib/mcs51.lib        [ crtstart.rel ]\n"
        with self.assertRaisesRegex(ValueError, "GPL-2.txt, SDCC-MCS51-runtime.json, SDCC-MCS51-runtime.txt"):
            validate_image_notices(notice, "8051", plan, lock, selected, {})
        with self.assertRaisesRegex(ValueError, "SDCC object lacks reviewed notice terms"):
            validate_image_notices(notice, "8051", plan, lock, "sdcc-lib/mcs51.lib   [ extra.rel ]", {})

    def test_unknown_linked_sdcc_runtime_requires_reviewed_notice_identity(self):
        plan = {"build": {"backend": "sdcc"}}
        lock = {"tools": {"libraries": {"mcs51.lib": "f" * 64}}}
        selected = "sdcc-lib/mcs51.lib        [ crtstart.rel ]\n"
        with self.assertRaisesRegex(ValueError, "SDCC runtime archive lacks reviewed notice terms: mcs51.lib"):
            validate_image_notices(notice, "8051", plan, lock, selected, {})
