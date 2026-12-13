"""Exercise linked membership, provenance, reassembly drift and refusal to promote."""
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

from engineering.release.internal_candidate import compare
from engineering.release.internal_environment import inventory, verify_environment, verify_tools
from engineering.release.linked_inventory import (
    archive_members, attach_inputs, checked, compiler_archive, elf_dependencies, system_input,
)
from engineering.release.release_sbom import Inventory, sha
from xplat_engine.verification.notices import idf_link_notice, linked_inputs, linked_notices


class InternalCandidateTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def test_only_retained_members_of_the_resolved_multilib_are_attributed(self):
        # A real GNU linker map, with the same logical roots used by the native adapter.
        archives = {
            "esp-idf/newlib/libnewlib.a": {"locks": "int lock(void) { return 2; }",
                                           "discard": "int unused(void) { return 7; }"},
            "tc/no-rtti/libc.a": {"environ": "int environ_data = 1;"},
            "sdk/components/xtensa/libxt_hal.a": {"state": "int state(void) { return 4; }"},
            "esp-idf/main/libmain.a": {"main": "extern int environ_data, lock(void), state(void);"
                                              "int run(void) { return environ_data + lock() + state(); }"},
        }
        for path, objects in archives.items():
            (self.root / path).parent.mkdir(parents=True)
            for name, text in objects.items():
                subprocess.run(["gcc", "-x", "c", "-g", "-ffunction-sections", "-c", "-", "-o", name + ".o"],
                               cwd=self.root, input=text, text=True, check=True)
                subprocess.run(["ar", "rcs", path, name + ".o"], cwd=self.root, check=True)
        subprocess.run(["gcc", "-nostdlib", "-no-pie", "-Wl,-e,run,--gc-sections,-Map=link.map,--whole-archive",
                        *archives, "-Wl,--no-whole-archive", "-o", "app.elf"], cwd=self.root, check=True)
        link_map = (self.root / "link.map").read_text().replace("tc/", "/XPLAT_TOOLCHAIN/").replace("sdk/", "/XPLAT_SDK/")
        self.assertIn("discard.o", link_map)
        elf = (self.root / "app.elf").read_bytes()
        self.assertFalse(elf_dependencies(elf))
        tc = self.root / "tc/no-rtti/libc.a"
        files = {"app.elf": elf, "link.map": link_map.encode()}
        plan = {"esp_idf": {"components": {"main": {"sources": ["project/main.c"]}}},
                "build": {"config": {"framework": "esp-idf", "sdk_commit": "a" * 40}}}
        tools = dict(sdk=dict(commit="a" * 40), sdk_toolchain=dict(machine="fixture"),
                     compiler_runtime_files={"default/libc.a": "1" * 64, "no-rtti/libc.a": sha(tc.read_bytes())})
        files["platform.lock"] = json.dumps(dict(tools=tools)).encode()
        notice = idf_link_notice(plan, json.loads(files["platform.lock"]), link_map, elf)
        boot = idf_link_notice(plan, json.loads(files["platform.lock"]), link_map, elf, boot=True)
        self.assertEqual(boot["inputs"]["esp-idf/main/libmain.a"]["source"],
                         "components/bootloader/subproject/main")
        self.assertEqual(notice["public_distribution"], "BLOCKED")
        # Without matching binaries the archived product cannot issue a notice.
        files["app.bin"] = b""
        with self.assertRaisesRegex(ValueError, "missing app image header"):
            list(linked_notices("gateway-app", plan, files.__getitem__))
        selected = notice["inputs"]
        self.assertEqual(len(selected), 4)
        self.assertEqual(set(selected["esp-idf/newlib/libnewlib.a"]["members"]), {"locks.o"})
        self.assertEqual(selected["/XPLAT_SDK/components/xtensa/libxt_hal.a"]["origin"], "esp-idf")
        runtime = selected["/XPLAT_TOOLCHAIN/no-rtti/libc.a"]
        self.assertEqual(runtime["sha256"], sha(tc.read_bytes()))
        self.assertEqual(runtime["terms"], ["share/licenses/newlib/COPYING.NEWLIB"])
        self.assertEqual(runtime["runtime"], "no-rtti/libc.a")
        archive_members(tc, runtime["members"])
        contribution = runtime["members"]["environ.o"]
        line = "\n .rodata.fixture.str1.1\n    " + contribution["address"] + " 0xfffe "
        suffix = "\n" + contribution["section"] + line + "/XPLAT_TOOLCHAIN/no-rtti/libc.a(environ.o)\n"
        self.assertEqual(linked_inputs(link_map + suffix, elf), linked_inputs(link_map, elf))
        with self.assertRaisesRegex(ValueError, "pooled string"):
            linked_inputs(link_map + suffix.replace("environ.o", "discard.o"), elf)
        with self.assertRaisesRegex(ValueError, "outside allocated"):
            linked_inputs(link_map + suffix.replace(".str1.1", ".data"), elf)
        with self.assertRaisesRegex(ValueError, "unknown linked members"):
            archive_members(tc, ["wrong.o"])
        with self.assertRaisesRegex(ValueError, "no retained"):
            linked_inputs(link_map.split("Linker script and memory map")[0], elf)
        del tools["compiler_runtime_files"]["no-rtti/libc.a"]
        files["platform.lock"] = json.dumps(dict(tools=tools)).encode()
        with self.assertRaisesRegex(ValueError, "unlocked compiler runtime"):
            idf_link_notice(plan, json.loads(files["platform.lock"]), link_map, elf)

    def test_runtime_and_distribution_records_reject_missing_or_changed_terms(self):
        path = self.root / "toolchain.tar"
        name = "share/licenses/newlib/COPYING.NEWLIB"
        with tarfile.open(path, "w") as archive:
            for filename, data in (("libg.a", b"archive"), (name, b"terms")):
                member = tarfile.TarInfo(filename)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
            member = tarfile.TarInfo("libc.a")
            member.type = tarfile.LNKTYPE
            member.linkname = "libg.a"
            archive.addfile(member)
        actual = {"libc.a": sha(b"archive"), name: sha(b"terms")}
        compiler_archive(path, actual)
        for changed in ({name: sha(b"changed")}, {"missing.a": sha(b"archive")}):
            with self.assertRaisesRegex(ValueError, "differs|missing"):
                compiler_archive(path, changed)
        records = {"libc.a": dict(name="newlib libc.a", version="fixture", location="NOASSERTION",
                                  source="no-rtti/libc.a", relationship="STATIC_LINK", terms=[name])}
        with self.assertRaisesRegex(ValueError, "missing used notice"):
            attach_inputs(Inventory(), "gateway", "ELF", records, {})
        inv = Inventory()
        attach_inputs(inv, "gateway", "ELF", records, {name: b"terms"})
        sid = records["libc.a"]["spdx_id"]
        self.assertIn(("ELF", "STATIC_LINK", sid), inv.relations)
        self.assertEqual(inv.packages[sid]["licenseConcluded"], "NOASSERTION")
        self.assertTrue(any(r == "DOCUMENTATION_OF" and t == sid for _, r, t in inv.relations))

    def test_host_dependencies_are_read_from_elf(self):
        path = self.root / "consumer"
        subprocess.run(["gcc", "-x", "c", "-", "-o", path], check=True,
                       input=b"int main(void) {return 0;}")
        deps = elf_dependencies(path.read_bytes())
        self.assertEqual(deps["libc.so.6"], "DT_NEEDED")
        self.assertIn("PT_INTERP", deps.values())

    def test_unknown_host_runtime_cannot_be_attributed_to_glibc(self):
        with self.assertRaisesRegex(ValueError, "unclassified Host runtime"):
            system_input(self.root / "unclassified.so", "unclassified.so", {})

    def test_different_compiler_runtime_and_docs_environment_are_refused(self):
        binary = self.root / "gcc"
        binary.write_bytes(b"pinned")
        expected = inventory(self.root)
        frozen = dict(commands={"gcc": expected["gcc"], "python3": sha(b"interpreter")},
                      documentation={"pandoc": "3"}, files=expected)
        tools = dict(compiler_target="x86_64-linux-gnu", gcc=dict(sha256=expected["gcc"]),
                     python=dict(sha256=sha(b"interpreter")))
        verify_tools(frozen, tools)
        binary.write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "wrong input digest"):
            checked(binary, expected["gcc"])
        with self.assertRaisesRegex(ValueError, "different product tool"):
            verify_tools(frozen, dict(tools, gcc=dict(sha256=sha(binary.read_bytes()))))
        with self.assertRaisesRegex(ValueError, "different build environment: files"):
            verify_environment(frozen, dict(frozen, files=inventory(self.root)))
        with self.assertRaisesRegex(ValueError, "documentation"):
            verify_environment(frozen, dict(frozen, documentation={"pandoc": "2"}))
        binary.write_bytes(b"pinned")
        verify_environment(frozen, dict(frozen, files=inventory(self.root)))

    def test_rehashed_or_partial_publication_cannot_match_reconstruction(self):
        baseline, candidate = self.root / "reference", self.root / "candidate"
        for root in (baseline, candidate):
            root.mkdir()
            (root / "software.spdx.json").write_bytes(b"selected runtime")
            (root / "SHA256SUMS").write_text(sha(b"selected runtime") + "  software.spdx.json\n")
        compare(candidate, baseline)
        (candidate / "software.spdx.json").write_bytes(b"missing runtime")
        (candidate / "SHA256SUMS").write_text(sha(b"missing runtime") + "  software.spdx.json\n")
        with self.assertRaisesRegex(ValueError, "software.spdx.json"):
            compare(candidate, baseline)
        (candidate / "software.spdx.json").unlink()
        with self.assertRaisesRegex(ValueError, "software.spdx.json"):
            compare(candidate, baseline)
