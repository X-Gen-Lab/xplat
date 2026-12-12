"""Build and bind the same C99 wire implementation used by the MCU ports."""
import ctypes
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[4]
CAPACITY = 16
OCTETS = ctypes.POINTER(ctypes.c_uint8)


class NativeWire:
    def __init__(self, folder):
        library = folder / "fleet-link.so"
        subprocess.run(["cc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-Os",
                        "-shared", "-fPIC", "-I", ROOT / "platform/components/adapters/link-v1/include",
                            "-I", ROOT / "platform/components/foundation.crc16/include",
                        ROOT / "platform/components/adapters/link-v1/src/xplat_link.c", ROOT / "tests/system/models/fleet/link_host.c",
                        "-o", library], check=True)
        self.lib = ctypes.CDLL(str(library))
        types = {
            "fleet_receiver_new": (ctypes.c_void_p, []),
            "fleet_receiver_free": (None, [ctypes.c_void_p]),
            "fleet_receiver_reset": (None, [ctypes.c_void_p]),
            "fleet_receiver_feed": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_uint8, OCTETS,
                                                    ctypes.POINTER(ctypes.c_size_t)]),
            "xplat_link_encode": (ctypes.c_size_t, [OCTETS, ctypes.c_size_t,
                                                    OCTETS, ctypes.c_size_t]),
        }
        for name, (result, arguments) in types.items():
            function = getattr(self.lib, name)
            function.restype = result
            function.argtypes = arguments

    def new_receiver(self):
        receiver = self.lib.fleet_receiver_new()
        if not receiver:
            raise MemoryError("cannot allocate Host node receiver")
        return receiver

    def encode(self, payload):
        if len(payload) > CAPACITY:
            raise ValueError("application payload exceeds the remote capacity")
        data = (ctypes.c_uint8 * len(payload)).from_buffer_copy(payload)
        out = (ctypes.c_uint8 * (2 * (CAPACITY + 3) + 2))()
        size = self.lib.xplat_link_encode(data, len(data), out, len(out))
        if not size:
            raise ValueError("C encoder rejected application payload")
        return bytes(out[:size])

    def feed(self, receiver, fragment):
        out = (ctypes.c_uint8 * CAPACITY)()
        length = ctypes.c_size_t()
        for octet in fragment:
            result = self.lib.fleet_receiver_feed(receiver, octet, out, ctypes.byref(length))
            if result:
                yield bytes(out[:length.value]) if result > 0 else None
