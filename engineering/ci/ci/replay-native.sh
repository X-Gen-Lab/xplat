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
    (
        export XPLAT_SDK_HOME="$work/registry"
        # /opt is read-only. Keep installer locks private and verify the pinned archives offline.
        mkdir "$work/modules"
        cp /opt/xplat-zephyr-modules/*.tar.gz "$work/modules/"
        python3 xplat.py sdk install zephyr-stm32@4.2.0 --offline --cache "$work/modules" --from /opt/xplat-sdk-zephyr
        python3 xplat.py sdk verify zephyr-stm32@4.2.0 > "$work/installed-board.json"
        cp -R examples/native/zephyr-stm32 "$work/consumer"
        args=(--project "$work/consumer/project.json" --out-dir "$work/board")
        python3 xplat.py configure "${args[@]}"
        python3 xplat.py build --locked "${args[@]}"
        python3 xplat.py verify "${args[@]}"
        runner=(/opt/renode_*-portable/renode)
        [[ "${#runner[@]}" == 1 && -x "${runner[0]}" ]]
        export PATH="${runner[0]%/*}:$PATH"
        python3 engineering/ci/ci/replay-zephyr-stm32.py "$work/board/current" > /out/zephyr-stm32-model.json

        # Preserve the console transcript but make main fail in a separate consumer.
        cp -R examples/native/zephyr-stm32 "$work/failing"
        sed -i 's/    return 0;/    return 23;/' "$work/failing/application.c"
        args=(--project "$work/failing/project.json" --out-dir "$work/failure")
        python3 xplat.py build "${args[@]}"
        if python3 engineering/ci/ci/replay-zephyr-stm32.py "$work/failure/current" > "$work/status.log" 2>&1; then
            exit 1
        fi
        grep -F 'expected one successful Zephyr main return, observed [23]' "$work/status.log"
    )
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

# The native jobs precede final assembly. Build the consumer inputs privately, then
# require their digests to match the assembler's bytes before accepting this run.
if [[ "${2:-}" == first ]]; then
    export PIP_FIND_LINKS=/opt/xplat-release-archives
    bash engineering/ci/ci/release-python.sh "$work/packaging" "$work/cache"
    git clone -q --no-local . "$work/source"
    cd "$work/source"
    SOURCE_DATE_EPOCH=$(git show -s --format=%ct HEAD)
    export SOURCE_DATE_EPOCH
    export PYTHONHASHSEED=0 TZ=UTC
    umask 022
    py="$work/packaging/bin/python"
    "$py" -I -m build --no-isolation --sdist --outdir "$work/assets"
    "$py" -I -m pip wheel --no-deps --no-build-isolation --no-index --no-cache-dir \
        --wheel-dir "$work/assets" "$work/assets"/*.tar.gz
    PYTHONPATH=host/src "$py" - "$work/assets" <<'PYTHON'
from pathlib import Path
import sys
from engineering.release.release_layout import Source, build_sdk, platform_sources
source = Source("HEAD")
name = source.layout.platform
(Path(sys.argv[1]) / name).write_bytes(build_sdk(source.blob, platform_sources(source.blob),
                                                 name.removesuffix(".tar.gz"), source.epoch))
PYTHON
    python3 tests/independent/installed_matrix.py --suite "$1" --wheel "$work/assets"/*.whl --out "$work/installed"
    python3 tests/independent/installed_matrix.py --suite "$1" --wheel "$work/assets"/*.whl \
        --bundle "$work/assets"/xplat-platform-*.tar.gz --out "$work/relocated"
    (cd "$work/assets" && sha256sum *.whl xplat-platform-*.tar.gz) > /out/native-receipt/consumers.sha256
fi
