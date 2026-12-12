"""Exercise the repository policy at its checkout entry point."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = next(directory for directory in Path(__file__).resolve().parents if (directory / "VERSION").is_file())
CHECK = ROOT / "engineering/quality/check_architecture.py"
HOST = "host/src/xplat_engine"
INVENTORY = "host/packaging/files.txt"
RUNNER = "engineering/ci/check.sh"
DISCOVERY = "python3 engineering/quality/test_discovery.py"
EXCEPTIONS = "engineering/quality/exceptions.json"
ADR = "docs/decisions/0001-fixture-constraint.md"
HEADER = "platform/contracts/core/status.h"
CONTRACT = "platform/contracts/core/component.json"
ONE_TEST = "import unittest\nclass Fixture(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n"


def module(name, **fields):
    return dict(schema=2, kind="component", id=name, version="1.0.0", sources=[], headers=[],
                dependencies=[], provides={}, requires={}, uses=[]) | fields


class ArchitectureContractTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.git("init", "-q")
        self.host_files = {
            f"{HOST}/__init__.py": "",
            f"{HOST}/cli/__init__.py": "",
            f"{HOST}/cli/main.py": "from ..infrastructure.encoding import encode\n",
            f"{HOST}/infrastructure/__init__.py": "",
            f"{HOST}/infrastructure/encoding.py": "def encode(value):\n    return value.encode()\n",
            f"{HOST}/resolver/__init__.py": "",
        }
        for path, text in self.host_files.items():
            self.write(path, text)
        for path in ("README.md", "examples/README.md", "products/example/README.md", "licenses/local.txt", ADR):
            self.write(path, "Architecture test fixture.\n")
        self.write("tests/test_example.py", ONE_TEST)
        self.write(RUNNER, f"{DISCOVERY} -s tests -v\n")
        for schema in (ROOT / "platform/schemas").glob("*.schema.json"):
            self.write(f"platform/schemas/{schema.name}", schema.read_text())
        self.write(CONTRACT, module("contract.core", headers=["status.h"]))
        self.write(HEADER, "#include <stdint.h>\n")
        self.write(INVENTORY, self.inventory(HEADER, CONTRACT))

    def git(self, *arguments):
        return subprocess.run(["git", *arguments], cwd=self.root, check=True, capture_output=True)

    def write(self, path, contents):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(contents, (dict, list)):
            contents = json.dumps(contents)
        target.write_text(contents, encoding="utf-8")

    def inventory(self, *additions):
        return "\n".join(sorted((*self.host_files, *additions))) + "\n"

    def invoke(self):
        self.git("add", "-A")
        return subprocess.run([sys.executable, CHECK, "--repo", self.root], capture_output=True, text=True)

    def succeeds(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Architecture checks passed", result.stdout)

    def refuses(self, *diagnostics):
        result = self.invoke()
        self.assertEqual(result.returncode, 1, result.stdout)
        for message in diagnostics:
            self.assertIn(message, result.stderr)

    def test_checks_an_owned_and_trackable_tree(self):
        self.succeeds()

    def test_refuses_unowned_root_files_and_generated_outputs(self):
        self.write("obsolete/empty.txt", "")
        self.write("platform/providers/bsp/avr/app.hex", ":00000001FF")
        self.refuses("unexpected top-level directory", "tracked generated output or archive")

    def test_refuses_paths_that_resolve_outside_a_tracked_regular_file(self):
        (self.root / "platform/dependencies").mkdir()
        (self.root / "platform/dependencies/input").symlink_to("../../README.md")
        self.refuses("tracked path must be a regular checkout file")

    def test_refuses_engineering_imports_and_unapproved_import_mechanisms(self):
        self.write(f"{HOST}/cli/main.py",
                   "from engineering.history import replay\n"
                   "from xplat_engine.sdk import xplat\n"
                   "from importlib import import_module as load\n"
                   "from sys import path as search\n"
                   "load('pkg')\n"
                   "search.insert(0, 'data')\n")
        self.refuses("forbidden Host dependency engineering.history",
                     "forbidden Host dependency xplat_engine.sdk.xplat",
                     "unapproved dynamic-import importlib.import_module", "unapproved import-path sys.path.insert")

    def test_refuses_reverse_dependencies_and_function_local_cycles(self):
        self.write(f"{HOST}/cli/main.py", "from . import extra\n")
        self.write(f"{HOST}/cli/extra.py", "def apply():\n    from . import main\n")
        self.write(f"{HOST}/infrastructure/encoding.py", "from .. import resolver\n")
        self.refuses("cannot depend on xplat_engine.resolver", "Host import cycle")

    def test_refuses_duplicate_python_module_identity(self):
        self.write(f"{HOST}/infrastructure/encoding/__init__.py", "")
        self.refuses("duplicate Host module identity xplat_engine.infrastructure.encoding")

    def test_refuses_boundary_escape_and_bad_pinned_hardware_references(self):
        self.write("platform/hardware/socs/demo.json", {"kind": "soc", "core": "../cores/missing.json"})
        self.write("platform/components/sample/component.json",
                   module("sample", sources=["@xplat/engineering/ci/private.c"]))
        self.refuses("must refer to a tracked core declaration", "reference leaves Platform")

    def test_refuses_duplicate_manifest_ids_missing_dependencies_and_schema_refs(self):
        self.write("platform/components/alpha/component.json", module("sample", dependencies=["not.installed"]))
        self.write("platform/components/beta/component.json", module("sample"))
        self.write("platform/schemas/sample.schema.json",
                   {"$schema": "https://json-schema.org/draft/2020-12/schema", "$ref": "#/$defs/Missing"})
        self.refuses("missing module not.installed", "duplicate module ID sample", "unresolved JSON Schema reference")

    def test_refuses_public_contract_provider_and_undeclared_sibling_headers(self):
        self.write("platform/providers/device/foo/private.h", "int foo(void);\n")
        other = "platform/contracts/io"
        self.write(f"{other}/component.json", module("contract.io", headers=["packet.h"]))
        self.write(f"{other}/packet.h", "#include <freertos/task.h>\n#include \"status.h\"\n")
        self.write("platform/components/temp_component/component.json",
                   module("example", sources=["main.c"]))
        self.write("platform/components/temp_component/main.c", '#include "private.h"\n')
        self.refuses("undeclared contract include 'freertos/task.h'", "undeclared contract include 'status.h'",
                     "includes undeclared platform header 'private.h'")

    def test_refuses_module_sources_under_a_different_owner(self):
        self.write("platform/components/shared/sample.c", "")
        self.write("platform/components/sample/component.json", module("sample", sources=["../shared/sample.c"]))
        self.refuses("sources must be owned by the declaring module")

    def test_refuses_unowned_platform_source_and_unknown_manifest_fields(self):
        self.write("platform/components/orphan/sample.c", "int sample(void) { return 0; }\n")
        self.write("platform/components/sample/component.json", module("sample", unknown=1))
        self.write("platform/schemas/invalid.schema.json",
                   {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "nonexistent"})
        self.refuses("Platform input has no owning declaration", "invalid public declaration",
                     "'nonexistent' is not valid")

    def test_public_schema_is_owned_by_its_canonical_path(self):
        canonical = self.root / "platform/schemas/product.schema.json"
        self.write("platform/schemas/extra/product.schema.json", canonical.read_text())
        self.refuses("duplicate public schema identity, owned by platform/schemas/product.schema.json")
        canonical.unlink()
        self.refuses("required public schema is missing")

    def test_distribution_closure_rejects_missing_formal_source_and_historical_input(self):
        self.write("engineering/history/replay.py", "")
        self.write(INVENTORY, "engineering/history/replay.py\n")
        self.refuses("belongs outside the formal distribution", "formal Host source missing from installation")

    def test_requires_a_discovery_pass_for_each_tracked_python_test(self):
        self.write("tests/system/update/test_interruptions.py", ONE_TEST)
        self.refuses("expected one unittest discovery pass, found 0")
        self.write("tests/host/__init__.py", "")
        self.refuses("set unittest -t . for test packages that shadow repository names: host")
        self.write(RUNNER, f"{DISCOVERY} -s tests -t . -v\n"
                   f"{DISCOVERY} -s tests/system/update -v\n")
        self.succeeds()
        self.write("tests/system/__init__.py", "")
        self.write("tests/system/update/__init__.py", "")
        self.refuses("expected one unittest discovery pass, found 2")

    def test_discovery_checks_patterns_and_duplicate_commands(self):
        self.write(RUNNER, f"{DISCOVERY} -s tests -p 'unmatched*.py' -v\n")
        self.refuses("expected one unittest discovery pass, found 0")
        command = f"{DISCOVERY} -s tests -v\n"
        self.write(RUNNER, command * 2)
        self.refuses("expected one unittest discovery pass, found 2")

    def test_discovery_refuses_empty_and_expected_failure_in_pinned_run(self):
        for name in ("test_discovery.py", "check_architecture.py", "host_dependencies.py", "platform_dependencies.py"):
            self.write(f"engineering/quality/{name}", (CHECK.parent / name).read_text())
        command = [sys.executable, self.root / "engineering/quality/test_discovery.py", "-s", "tests", "-v"]
        def own_run():
            self.git("add", "-A")
            return subprocess.run(command, cwd=self.root, capture_output=True, text=True,
                                  env=dict(os.environ, XPLAT_REQUIRE_ALL_TESTS="1"))
        self.assertEqual(own_run().returncode, 0)
        self.write("tests/test_example.py", "import unittest\nclass Fixture(unittest.TestCase):\n    pass\n")
        empty = own_run()
        self.assertEqual(empty.returncode, 1)
        self.assertIn("discovered no test cases", empty.stderr)
        self.write("tests/test_example.py", ONE_TEST.replace("    def", "    @unittest.expectedFailure\n    def")
                   .replace("assertEqual(1, 1)", "assertEqual(1, 2)"))
        failure = own_run()
        self.assertEqual(failure.returncode, 1)
        self.assertIn("Pinned qualification requires all discovered tests", failure.stderr)

    def test_accepts_only_the_pinned_bytes_at_a_legacy_path(self):
        fixture = "engineering/records/historical.log"
        digest = hashlib.sha256(b"Historical bytes\n").hexdigest()
        self.write(fixture, "Historical bytes\n")
        self.write(EXCEPTIONS, {
            "schema": 1,
            "exceptions": [],
            "pinned_artifacts": [{"decision": ADR, "reason": "Historic observation", "exit": "Archive is verified",
                                  "files": {fixture: digest}}],
        })
        self.succeeds()
        self.write(fixture, "Changed bytes\n")
        self.refuses("tracked generated output or archive", "unused exception")

    def test_refuses_wildcard_exception_even_when_its_adr_exists(self):
        self.write(EXCEPTIONS, {
            "schema": 1, "pinned_artifacts": [],
            "exceptions": [{"kind": "distribution", "values": ["engineering/*"],
                            "decision": ADR, "reason": "Migration", "exit": "After release"}],
        })
        self.refuses("exception must name concrete values")


if __name__ == "__main__":
    unittest.main()
