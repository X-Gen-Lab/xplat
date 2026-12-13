#!/usr/bin/env bash
# Build a fresh, private integration workspace. Keep generated vendor material on this runner.
set -euo pipefail
work=$(realpath -m "$1")
mkdir "$work"
export XPLAT_SDK_HOME="$work/registry" PYTHONPATH="$PWD/host/src" PYTHONDONTWRITEBYTECODE=1
python3 - <<'PY' > "$work/sdks.txt"
import json
from pathlib import Path
from xplat_engine.model.native_sdk import release_name

product = json.loads(Path("products/stm32-robot-controller/product.json").read_text())
sdks = set()
for image in product["images"]:
    target = json.loads(Path("platform/targets", image["target"] + ".json").read_text())
    if "source_sdk" in target:
        sdks.add(target["source_sdk"]["id"])
    elif target["backend"] == "native":
        sdks.add(release_name(target["config"]))
for sdk in sorted(sdks):
    print(sdk)
PY
while read -r sdk; do
    case "$sdk" in
        esp-idf@*)
            tool=engineering/ci/ci/prepare-idf55.py
            python3 -I "$tool" fetch --sdk "$sdk" --cache "$work/inputs"
            PIP_NO_INDEX=1 python3 -I "$tool" restore --sdk "$sdk" --cache "$work/inputs" --runtime "$work/$sdk"
            python3 xplat.py sdk install "$sdk" --from "$work/$sdk" --in-place
            ;;
        stm32cube-*) python3 xplat.py sdk install "$sdk" --cache "$work/archives" ;;
        *) echo "No robot CI bootstrap for $sdk" >&2; exit 1 ;;
    esac
    python3 xplat.py sdk verify "$sdk" > "$work/$sdk.json"
done < "$work/sdks.txt"
python3 engineering/scripts/ecosystem.py cache --registry "$work/upstream"
python3 engineering/ci/ci/replay-stm32-robot.py --registry "$work/upstream" --out "$work/robot"
python3 engineering/ci/ci/replay-esp-outcome.py
