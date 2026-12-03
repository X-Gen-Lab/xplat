import unittest

from ab_update import Device, Flash


class PowerCut(Exception):
    pass


def cut_after(boundary):
    def interrupt(step):
        if step == boundary:
            raise PowerCut(step)
    return interrupt


class UpdateTests(unittest.TestCase):
    old = b"installed"
    new = b"candidate!"
    chunk = 4

    def flash(self):
        return Flash(self.old, capacity=32)

    def staged(self):
        flash = self.flash()
        device = Device(flash)
        self.assertEqual(device.boot(), self.old)
        device.stage(self.new, self.chunk)
        return flash

    def test_cut_at_every_staging_boundary(self):
        for boundary in ("erased", "wrote:4", "wrote:8", "wrote:10", "checked", "published"):
            with self.subTest(boundary=boundary):
                flash = self.flash()
                device = Device(flash, cut_after(boundary))
                device.boot()
                with self.assertRaises(PowerCut):
                    device.stage(self.new, self.chunk)
                cold = Device(flash)
                if boundary == "published":
                    self.assertEqual(cold.boot(), self.new)
                    self.assertEqual(Device(flash).boot(), self.old)
                else:
                    self.assertEqual(cold.boot(), self.old)
                    cold.stage(self.new, self.chunk)
                    self.assertEqual(Device(flash).boot(), self.new)

    def test_cut_after_attempt_marker_recovers_confirmed(self):
        flash = self.staged()
        with self.assertRaises(PowerCut):
            Device(flash, cut_after("trial_marked")).boot()
        self.assertEqual(Device(flash).boot(), self.old)

    def test_cut_during_revert_is_idempotent(self):
        flash = self.staged()
        self.assertEqual(Device(flash).boot(), self.new)
        with self.assertRaises(PowerCut):
            Device(flash, cut_after("reverted")).boot()
        self.assertEqual(Device(flash).boot(), self.old)
        self.assertEqual(Device(flash).boot(), self.old)

    def test_cut_after_confirmation_persists_and_slots_can_reverse(self):
        flash = self.staged()
        trial = Device(flash, cut_after("confirmed"))
        self.assertEqual(trial.boot(), self.new)
        with self.assertRaises(PowerCut):
            trial.confirm()
        active = Device(flash)
        self.assertEqual(active.boot(), self.new)
        active.stage(b"third", self.chunk)
        self.assertEqual(Device(flash).boot(), b"third")
        self.assertEqual(Device(flash).boot(), self.new)

    def test_pending_trial_protects_slots_and_confirmation(self):
        flash = self.flash()
        active = Device(flash)
        active.boot()
        active.stage(self.new, self.chunk)
        with self.assertRaises(RuntimeError):
            active.confirm()
        with self.assertRaises(RuntimeError):
            active.stage(b"another", 1)
        trial = Device(flash)
        self.assertEqual(trial.boot(), self.new)
        with self.assertRaises(RuntimeError):
            trial.stage(b"another", 1)
        trial.confirm()
        self.assertEqual(Device(flash).boot(), self.new)

    def test_readback_mismatch_leaves_old_image_bootable(self):
        flash = self.flash()

        def introduce_write_error(step):
            if step == "wrote:4":
                flash.slots[1][0] ^= 1

        active = Device(flash, introduce_write_error)
        active.boot()
        with self.assertRaises(ValueError):
            active.stage(self.new, self.chunk)
        self.assertEqual(Device(flash).boot(), self.old)

    def test_invalid_input_preserves_storage(self):
        flash = self.flash()
        active = Device(flash)
        active.boot()
        for image, chunk in ((b"", 4), (b"x" * 33, 4), (self.new, 0)):
            with self.subTest(image=image, chunk=chunk):
                with self.assertRaises(ValueError):
                    active.stage(image, chunk)
                self.assertEqual(flash.slots, [self.old, b""])
                self.assertIsNone(flash.record.candidate)


if __name__ == "__main__":
    unittest.main()
