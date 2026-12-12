"""Repeat the gateway service-only model on two independent cold flash images."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from model_support import check, check_generation, load_probe


def run(args):
    folder = args.evidence.resolve(strict=True)
    model = load_probe(args.probe)
    here = Path(__file__).resolve().parent
    digest = check_generation(folder, sha256((here / "network/lifecycle.c").read_bytes()).hexdigest(),
                              source="project/network/lifecycle.c")
    config = json.loads((folder / "build-ir.json").read_bytes())
    check(config["target"] == "esp32s3-idf55" and config["application"] == "check.network",
          "expected the native network lifecycle image")
    results = []
    for number in (1, 2):
        events = model.probe(args.qemu, folder, rom=args.rom.resolve(strict=True), machine="esp32s3",
                             expected="Network lifecycle PASS")
        line, = [event["console"].strip() for event in events]
        observed = re.fullmatch(r"Network lifecycle PASS cycles=(\d+) before=(\d+) after=(\d+)", line)
        check(observed, f"missing lifecycle counters {line!r}")
        count, before, after = map(int, observed.groups())
        check(count == 6 and before > 0 and after + 512 >= before, f"unexpected restart result {line!r}")
        results.append({"boot": number, "cycles": count, "heap_before": before, "heap_after": after, "uart": line})
    print(json.dumps({"scope": "S3 model offline MQTT lifecycle, fresh flash per boot", "app_elf": digest,
                      "cycles": sum(row["cycles"] for row in results), "boots": results}, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--qemu", default="qemu-system-xtensa")
    parser.add_argument("--rom", required=True, type=Path)
    parser.add_argument("--probe", type=Path, default=Path(__file__).resolve().parents[3] /
                        "platform/providers/native/esp-idf/tests/qemu_probe.py")
    run(parser.parse_args())
