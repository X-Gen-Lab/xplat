"""An out-of-tree build backend that also records the linked executable's identity."""
import hashlib

from xplat_engine.backends.gnu import build, prepare, probe
from xplat_engine.backends.gnu import inspect as inspect_gnu


def inspect(plan, image, tools, env):
    result = inspect_gnu(plan, image, tools, env)
    payload = (image / "app.elf").read_bytes()
    result["meter_elf_sha256"] = hashlib.sha256(payload).hexdigest()
    return result
