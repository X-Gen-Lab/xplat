#!/usr/bin/env bash
# Called inside the offline build container. Rebuild from the same commit at a second SDK path.
set -euo pipefail
case "${1:?framework}" in
    esp-idf) target=esp32s3-idf; example=esp32s3 ;;
    zephyr) target=zephyr-native; example=zephyr ;;
    *) exit 2 ;;
esac
source "/opt/xplat-sdk-$1/environment"
python3 -I engineering/ci/ci/native-python-inputs.py --verify-installed "engineering/ci/ci/$1-python312-ubuntu24.txt"
python3 -I -m pip check
work=$(mktemp -d)
cp -R "examples/native/$example" "$work/first"
args=(--project "$work/first/project.json" --out-dir "$work/first/out")
python3 xplat.py configure "${args[@]}"
python3 xplat.py simulate --locked "${args[@]}"
if [[ "$1" == esp-idf ]]; then
    export IDF_PATH="/relocated/${IDF_PATH#/opt/}"
else
    export ZEPHYR_BASE="/relocated/${ZEPHYR_BASE#/opt/}"
fi
python3 engineering/release/release_matrix.py --capture-native "$target" \
    --current "$work/first/out/current" --out /out/native-receipt
if [[ "$1" == zephyr ]]; then
    cp -R examples/native/zephyr "$work/negative"
    touch "$work/foreign.h"
    sed -i "1i#include \"$work/foreign.h\"" "$work/negative/application.c"
    args=(--project "$work/negative/project.json" --out-dir "$work/negative/out")
    python3 xplat.py configure "${args[@]}"
    if python3 xplat.py build --locked "${args[@]}" > "$work/build.log" 2>&1; then
        exit 1
    fi
    grep -F "undeclared native compiler input:" "$work/build.log"
    test ! -e "$work/negative/out/current"
fi
