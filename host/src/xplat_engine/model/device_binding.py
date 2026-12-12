"""Validate the declared provider ABI for a static device initializer."""
import re

from xplat_engine.model.hardware import fields, obj, require, tokens


# These are C99 initializers, not C fragments supplied by manifests.
C_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*")
C_KEYWORDS = set("""auto break case char const continue default do double else enum extern
float for goto if inline int long register restrict return short signed sizeof static struct
switch typedef union unsigned void volatile while""".split())
FIELD = re.compile(r"(?:selector|function|clock_hz|(?:pin|param)\.[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*)")


def check_descriptors(module, where):
    if "device_bindings" not in module:
        return
    require(module["kind"] == "provider", f"{where}: only providers declare device_bindings")
    offers = {f"{key}@{major}" for key, major in module["provides"].items()}
    for contract, abi in obj(module["device_bindings"], where + " device_bindings").items():
        at = f"{where} {contract}"
        require(contract in offers and contract != "device.uart@1", f"{at}: undeclared or reserved static contract")
        fields(abi, ("header", "type", "init", "fields"), (), at)
        for key in ("type", "init"):
            value = abi[key]
            require(isinstance(value, str) and C_NAME.fullmatch(value) and value not in C_KEYWORDS,
                    f"{at}: invalid C identifier for {key}")
        header = abi["header"]
        require(isinstance(header, str) and re.fullmatch(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z][A-Za-z0-9_-]*\.h", header)
                and header != "xp_devices.h", f"{at}: invalid declared provider header name")
        members = tokens(abi["fields"], at + " fields")
        require(members and all(FIELD.fullmatch(member) for member in members),
                f"{at}: unknown static field, expected selector, function, clock_hz, pin.* or param.*")
