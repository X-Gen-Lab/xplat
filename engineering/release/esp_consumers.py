"""Cross-check standalone SDK builds, registry consumers and live lifecycle observations."""
from pathlib import Path
import re

from engineering.release.release_matrix import digest, document, encoded, require
from engineering.release.release_sbom import sha
from xplat_engine.verification.images import tested_image


CMAKE_OUTPUTS = ("xplat_consumer.elf", "xplat_consumer.bin", "xplat_consumer.map", "bootloader/bootloader.bin",
                 "partition_table/partition-table.bin", "config/sdkconfig.h")
RUNTIME = {"esp32c3-idf": 1, "esp32s3-idf55": 2}
OBSERVATIONS = {
    "managed-qr": ("XPLAT PASS enrollment QR width=25", ["esp_qrcode_generate", "qrcodegen_encodeText"]),
    "managed-touch": ("XPLAT PASS touch invalid IO rejected before transfer",
                      ["esp_lcd_touch_new_i2c_ft5x06", "esp_lcd_touch_register_interrupt_callback"]),
}


def normalized_map(out):
    build = out / "build"
    facts = document((build / "project_description.json").read_bytes())
    sdk = Path(facts["idf_path"])
    require(sdk.is_absolute() and len(sdk.parts) > 2, "invalid SDK path in CMake evidence")
    data = (build / "xplat_consumer.map").read_bytes()
    for path, alias in ((out, b"/WORK"), (sdk.parent, b"/SDK")):
        data = data.replace(str(path).encode() + b"/", alias + b"/")
    return sha(data)


def check_component_pair(src, evidence, expected):
    require(len(evidence) == 2, "require two CMake builds")
    normalized = []
    for result in evidence:
        files = dict(result["files"])
        require(result["commit"] == src.commit and result["level"] == "external-idf-build" and
                result["target"] == "esp32c3" and result["schema"] == 1 and result["sha256"] == expected and
                result["archive"] == f"xplat-idf-sdk-{src.layout.version}.zip" and
                set(files) == set(CMAKE_OUTPUTS) and all(re.fullmatch("[0-9a-f]{64}", v) for v in files.values())
                and re.fullmatch("[0-9a-f]{64}", result.get("normalized_map_sha256", "")) and
                {"xplat_link_encode", "xplat_link_init", "xplat_link_feed", "app_main"} <= set(result["symbols"])
                and {"xplat_link.c", "link_packet.c", "frame.cpp"} <= {Path(k).name for k in result["units"]}
                and result["tools"]["sdk"]["commit"] ==
                document(src.blob("platform/targets/esp32c3-idf.json"))["config"]["sdk_commit"],
                "incomplete or different CMake consumer")
        files.pop("xplat_consumer.map")
        normalized.append(dict(result, files=files))
    require(normalized[0] == normalized[1], "different external CMake builds")


def compare_consumers(src, paths):
    evidence = [document((side / "component/result.json").read_bytes()) for side in paths]
    check_component_pair(src, evidence, evidence[0]["sha256"])
    for side, result in zip(paths, evidence):
        out = side / "component"
        require(result["sha256"] == digest(out / result["archive"]) and
                result["normalized_map_sha256"] == normalized_map(out), "component or normalized MAP changed")
        for name, expected in result["files"].items():
            binary = out / "build" / name
            require(digest(binary) == expected and not (paths[0] / "component/build" / name).samefile(
                    paths[1] / "component/build" / name), "changed or shared CMake output")
    return sorted(evidence, key=encoded)


def runtime_marker(report, cores):
    marker = report["observations"][0]["console"]
    match = re.fullmatch(r"XPLAT PASS runtime cores=(\d+) min_free_stack_bytes=(\d+) min_heap=(\d+) "
                         r"reuses=(\d+) heap_before=(\d+) heap_after=(\d+)", marker)
    require(match and int(match[1]) == cores and min(map(int, match.groups())) > 0 and int(match[4]) >= 32
            and int(match[6]) >= int(match[5]), "failed runtime lifecycle or heap check")
    return {"cores": cores, "reuses": int(match[4])}


def validate_models(src, name, pair):
    registry = document(src.blob("engineering/ci/ci/managed-components.json"))
    require(len(pair) == 2, "require two consumer runs")
    normalized, attempts = [], set()
    managed = name == "managed"
    for result in pair:
        body = result["evidence"]
        images = body["consumers" if managed else "images"]
        require(body["commit"] == src.commit and set(images) == set(registry if managed else RUNTIME)
                and images.keys() == result["attempts"].keys(), f"{name}: missing consumers")
        stable = {}
        for key, row in images.items():
            target = "esp32c3-idf" if managed else key
            test = row["test"]
            attempt = result["attempts"][key]
            files = row["verified"]["files"] if managed else row["files"]
            require(re.fullmatch("[a-f0-9]{32}", attempt) and attempt not in attempts and test["level"] == "model"
                    and test["exit_code"] == 0 and test["model"] == target.split("-")[0] and
                    {"app.elf", "app.bin", "bootloader.bin", "partition-table.bin", "link.map", "platform.lock",
                     "build-ir.json", "resources.json", "flash-plan.json", "sdkconfig"} <= files.keys() and
                    files["test-result.json"] == sha(encoded(test)), f"{key}: incomplete execution evidence")
            attempts.add(attempt)
            if managed:
                marker, symbols = OBSERVATIONS[key]
                require(row["managed_sha256"] == registry[key] and row["symbols"] == symbols and
                        row["lock_sha256"] == files["platform.lock"] and row["verified"]["target"] == target and
                        row["verified"]["verified"] is True and row["verified"]["test_current"] is True and
                        {"console": marker} in test["observations"], f"{key}: incomplete managed observation")
                stable[key] = row
            else:
                observation = runtime_marker(test, RUNTIME[key])
                stable[key] = dict(test=dict(test, observations=[observation]),
                                   files={k: v for k, v in files.items() if k != "test-result.json"})
        normalized.append(stable)
    require(normalized[0] == normalized[1], f"{name}: independent results differ")


def model_pair(src, name, paths):
    pair = []
    for side in paths:
        body = document((side / name / "result.json").read_bytes())
        attempts = {}
        for key, row in body["consumers" if name == "managed" else "images"].items():
            require(key in (OBSERVATIONS if name == "managed" else RUNTIME), "unexpected model consumer")
            relative = Path(name) / key
            if name == "managed":
                relative /= "result"
            image, test, attempts[key] = tested_image(side / relative)
            other = paths[1] / relative / "current"
            files = row["verified"]["files"] if name == "managed" else row["files"]
            require(row["test"] == test and document((image / "manifest.json").read_bytes())["files"] == files and
                    not (paths[0] / relative / "current/app.elf").samefile(other / "app.elf"),
                    f"{key}: different or shared image")
        pair.append({"evidence": body, "attempts": attempts})
    validate_models(src, name, pair)
    return sorted(pair, key=encoded)
