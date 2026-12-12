"""Run inside the locked vendor Python, retaining one identified connection per operation."""
import argparse
import os
import sys


def flash(port, mac, chip, arguments):
    import esptool

    if arguments.count("--flash_size") != 1 or arguments[-1] == "--flash_size":
        raise ValueError("missing or ambiguous flash capacity")
    expected = arguments[arguments.index("--flash_size") + 1]
    device = esptool.detect_chip(port=port, connect_attempts=2)
    try:
        actual = device.CHIP_NAME.replace("-", "").lower()
        if actual != chip:
            raise ValueError(f"connected chip {actual} differs from selected {chip}")
        observed = bytes(device.read_mac("BASE_MAC")).hex(":")
        if observed != mac:
            raise ValueError("connected base MAC does not match the authorized device")
        if device.secure_download_mode or device.get_secure_boot_enabled() or device.get_flash_encryption_enabled():
            raise ValueError("protected device requires the authorized production workflow")
        if chip == "esp32" and any(device.get_chip_spi_pads()):
            raise ValueError("custom ESP32 flash routing requires a board-specific production workflow")
        # The ROM loader requires SPI attachment before probing RDID. With no argparse
        # namespace, esptool reports unknown capacity as None and never substitutes 4 MB.
        device.flash_spi_attach(0)
        detected = esptool.detect_flash_size(device)
        if detected != expected:
            raise ValueError(f"device flash capacity {detected or 'unknown'} differs from board {expected}")
        esptool.main(["--chip", chip, "--port", port, "write_flash", *arguments], esp=device)
    finally:
        device._port.close()


def monitor_session(vendor, ports, port, serial, arguments):
    """The pinned Monitor CLI can exit zero on a failed reader thread. Check actual serial open."""
    connected = False
    errors = []

    def identify():
        if not any(os.path.realpath(item.device) == os.path.realpath(port) and item.serial_number == serial
                   for item in ports()):
            raise ValueError("serial port does not match the selected USB serial number")

    class Reader(vendor.SerialReader):
        def open_serial(self, reset):
            nonlocal connected
            identify()
            super().open_serial(reset=False)
            identify()
            connected = True

        def _wait_for_reconnect(self, error):
            # A different device could be assigned the same port after unplugging.
            raise OSError(f"monitor disconnected from {port}: {error}") from error

        def run(self):
            try:
                super().run()
            except Exception as error:
                errors.append(error)

    class MonitorOnly(vendor.GDBHelper):
        def check_gdb_stub_trigger(self, line):
            return False  # Debugging has a separate authorization and adapter identity.

    identify()
    original = vendor.SerialReader, vendor.GDBHelper, sys.argv
    vendor.SerialReader, vendor.GDBHelper = Reader, MonitorOnly
    sys.argv = ["esp_idf_monitor", "--port", port, "--no-reset", "--open-port-attempts", "1",
                "--make", "false", "--decode-coredumps", "disable", "--decode-panic", "disable", *arguments]
    try:
        try:
            vendor.main()
        except SystemExit as error:
            if error.code not in (None, 0):
                raise
    finally:
        vendor.SerialReader, vendor.GDBHelper, sys.argv = original
    if errors:
        raise OSError(f"serial monitor failed: {errors[0]}") from errors[0]
    if not connected:
        raise OSError(f"serial monitor never opened {port}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port")
    parser.add_argument("device")
    parser.add_argument("chip")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        if args.arguments[:1] == ["monitor"]:
            from esp_idf_monitor import idf_monitor
            from serial.tools.list_ports import comports
            monitor_session(idf_monitor, comports, args.port, args.device,
                            ["--target", args.chip, *args.arguments[1:]])
        else:
            flash(args.port, args.device, args.chip, args.arguments)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
