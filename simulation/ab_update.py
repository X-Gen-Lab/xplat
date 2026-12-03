"""Serial, two-slot host model with atomic metadata and observable commit boundaries."""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class BootRecord:
    confirmed: int = 0
    candidate: int | None = None
    attempted: bool = False


class Flash:
    """All state that survives a simulated power cut."""

    def __init__(self, factory_image: bytes, capacity: int):
        if not 0 < len(factory_image) <= capacity:
            raise ValueError("factory image must fit in the slot")
        self.capacity = capacity
        self.slots = [bytearray(factory_image), bytearray()]
        self.record = BootRecord()


class Device:
    """Instantiate with the same flash on every power-up, then call boot()."""

    def __init__(self, flash: Flash, on_step: Callable[[str], None] = lambda step: None):
        self.flash = flash
        self.on_step = on_step
        self.running: int | None = None

    def _commit(self, record: BootRecord, step: str) -> None:
        self.flash.record = record
        self.on_step(step)

    def boot(self) -> bytes:
        if self.running is not None:
            raise RuntimeError("boot requires a fresh power-up")
        record = self.flash.record
        slot = record.confirmed
        if record.candidate is not None:
            if record.attempted:
                self._commit(BootRecord(record.confirmed), "reverted")
            else:
                self._commit(BootRecord(record.confirmed, record.candidate, True), "trial_marked")
                slot = record.candidate
        self.running = slot
        return bytes(self.flash.slots[slot])

    def stage(self, image: bytes, chunk_size: int) -> None:
        record = self.flash.record
        if self.running != record.confirmed or record.candidate is not None:
            raise RuntimeError("staging requires the confirmed image and no pending trial")
        if chunk_size <= 0 or not 0 < len(image) <= self.flash.capacity:
            raise ValueError("invalid image or chunk size")

        slot = 1 - record.confirmed
        target = self.flash.slots[slot]
        target.clear()
        self.on_step("erased")
        for offset in range(0, len(image), chunk_size):
            target.extend(image[offset:offset + chunk_size])
            self.on_step(f"wrote:{len(target)}")
        if target != image:
            raise ValueError("staged bytes differ from input")
        self.on_step("checked")
        self._commit(BootRecord(record.confirmed, slot), "published")

    def confirm(self) -> None:
        record = self.flash.record
        if record.candidate is None or self.running != record.candidate or not record.attempted:
            raise RuntimeError("confirmation requires a running trial")
        self._commit(BootRecord(record.candidate), "confirmed")
