"""Run inside the locked vendor Python. Keep the same serial session from identification to write."""
import argparse
import sys


def flash(port, mac, chip, arguments):
    import esptool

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
        esptool.main(["--chip", chip, "--port", port, "write_flash", *arguments], esp=device)
    finally:
        device._port.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port")
    parser.add_argument("mac")
    parser.add_argument("chip")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        flash(args.port, args.mac, args.chip, args.arguments)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
