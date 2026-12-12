#!/usr/bin/env bash
# Install the two v0.3 optional native replay environments into a dedicated directory.
set -euo pipefail
framework=${1:?choose zephyr or esp-idf}
repo=$(cd "$(dirname "$0")/../../.." && pwd)
case "$framework" in zephyr|esp-idf) ;; *) echo "expected zephyr or esp-idf" >&2; exit 2 ;; esac
destination=${2:?set a dedicated SDK/tool directory or use --check-inputs}
declare -A tool_url tool_digest
if [[ "$framework" == esp-idf ]]; then
    specs=$(python3 - "$repo/engineering/ci/ci/esp-idf-tools.json" <<'PY'
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

try:
    tools = json.loads(Path(sys.argv[1]).read_bytes())
    if set(tools) != {"xtensa-esp-elf", "qemu-xtensa"}:
        raise ValueError("expected the Xtensa compiler and QEMU archives")
    for name, item in sorted(tools.items()):
        if set(item) != {"url", "sha256"}:
            raise ValueError(f"unexpected archive fields: {name}")
        url, digest = item["url"], item["sha256"]
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or re.search(r"\s", url) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError(f"expected a pinned HTTPS archive: {name}")
        print(name, url, digest)
except (AttributeError, OSError, TypeError, ValueError) as error:
    sys.exit(f"ESP-IDF tool inputs: {error}")
PY
    )
    while read -r key url digest; do
        tool_url[$key]=$url
        tool_digest[$key]=$digest
    done <<< "$specs"
fi
if [[ "$destination" == --check-inputs ]]; then
    test -f "$repo/engineering/ci/ci/wheel-build-python312-ubuntu24.txt"
    test -f "$repo/engineering/ci/ci/$framework-python312-ubuntu24.txt"
    printf 'Native bootstrap inputs verified for %s\n' "$framework"
    exit
fi
root=$(realpath -m "$destination")
mkdir -p "$root"
python3 -m venv "$root/venv"
venv="$root/venv"

fetch() {
    local url=$1 path=$2 digest=$3
    if [[ ! -f "$path" ]]; then
        curl -fsSL --retry 3 "$url" -o "$path.partial"
        echo "$digest  $path.partial" | sha256sum --check --status
        mv "$path.partial" "$path"
    fi
    echo "$digest  $path" | sha256sum --check --status
}

install_python() (
    set -euo pipefail
    if ! "$venv/bin/python" -c '
import platform, sys
if sys.version_info[:3] != (3, 12, 16) or sys.platform != "linux" or platform.machine() != "x86_64":
    sys.exit(1)
release = platform.freedesktop_os_release()
sys.exit(not (release.get("ID") == "ubuntu" and release.get("VERSION_ID") == "24.04"))
'; then
        "$venv/bin/python" -m pip install --disable-pip-version-check -q "$@"
        return
    fi
    local builddir archives build_lock sdk_lock
    builddir=$(mktemp -d "$root/wheels.XXXXXX")
    trap 'rm -rf "$builddir"' EXIT
    archives="$root/python-archives"
    build_lock="$repo/engineering/ci/ci/wheel-build-python312-ubuntu24.txt"
    sdk_lock="$repo/engineering/ci/ci/$framework-python312-ubuntu24.txt"
    "$venv/bin/python" -I "$repo/engineering/ci/ci/native-python-inputs.py" --cache "$archives" "$build_lock" "$sdk_lock"
    # Both PEP 517 hooks and installations see only the verified local archives.
    unset PIP_FIND_LINKS
    export PIP_CONFIG_FILE=/dev/null PIP_NO_INDEX=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
    export SOURCE_DATE_EPOCH=315532800 PYTHONHASHSEED=0
    "$venv/bin/python" -m venv "$builddir/venv"
    local builder="$builddir/venv/bin/python"
    "$builder" -I -m pip install -q --find-links "$archives" --no-deps --require-hashes --only-binary=:all: -r "$build_lock"
    "$builder" -I -m pip wheel -q --find-links "$archives" --no-build-isolation \
        --no-deps --require-hashes -r "$sdk_lock" -w "$builddir/out"
    # Resolving by name avoids machine-local direct_url.json entries for the wheel directory.
    awk '!/^#/ && NF {print $1}' "$sdk_lock" > "$builddir/versions.txt"
    "$builder" -I -m pip --python "$venv/bin/python" install -q --find-links "$builddir/out" \
        --no-deps --no-compile --force-reinstall -r "$builddir/versions.txt"
    # The archived environment must also satisfy the selected SDK's own constraints.
    "$venv/bin/python" -I -m pip install -q --no-deps "$@"
    "$venv/bin/python" -I -m pip check
    "$venv/bin/python" -I "$repo/engineering/ci/ci/native-python-inputs.py" --verify-installed "$sdk_lock"
)

if [[ "$framework" == zephyr ]]; then
    sdk="$root/zephyr"
    commit=413b789deb391d3a37d06b463288a5fe765ee57e
    if [[ ! -e "$sdk" ]]; then
        draft=$(mktemp -d "$root/zephyr.XXXXXX")
        git -C "$draft" init -q
        git -C "$draft" fetch --depth=1 https://github.com/zephyrproject-rtos/zephyr.git "$commit"
        git -C "$draft" checkout -q --detach FETCH_HEAD
        mv "$draft" "$sdk"
    fi
    [[ "$(git -C "$sdk" rev-parse HEAD)" == "$commit" ]]
    install_python -r "$sdk/scripts/requirements-base.txt" \
        cmake==3.31.10 ninja==1.13.2 west==1.5.0
    {
        printf 'export ZEPHYR_BASE=%q\n' "$sdk"
        printf 'export PATH=%q:"$PATH"\n' "$venv/bin"
    } > "$root/environment"
else
    zip="$root/esp-idf-v5.4.2.zip"
    sdk="$root/esp-idf-v5.4.2"
    fetch https://github.com/espressif/esp-idf/releases/download/v5.4.2/esp-idf-v5.4.2.zip "$zip" \
        5fd4eb083a8a5007af4ea28bd04f0d595c9d310b86ad4321d9dd72fbaac2bcd2
    if [[ ! -e "$sdk" ]]; then
        draft=$(mktemp -d "$root/idf.XXXXXX")
        unzip -q "$zip" -d "$draft"
        mv "$draft/esp-idf-v5.4.2" "$sdk"
        rmdir "$draft"
    fi
    [[ "$(git -C "$sdk" rev-parse HEAD)" == f5c3654a1c2d2a01f7f67def7a0dc48e691f63c0 ]]
    tools="$root/tools"
    mkdir -p "$tools"
    constraints="$tools/espidf.constraints.v5.4.txt"
    fetch https://dl.espressif.com/dl/esp-idf/espidf.constraints.v5.4.txt "$constraints" \
        967336ab795c9a0acd638788edd851436cdcf5135d35dad49cadb3f4f53a5880
    install_python -r "$sdk/tools/requirements/requirements.core.txt" \
        -c "$constraints" cmake==3.31.10 ninja==1.13.2
    for key in xtensa-esp-elf qemu-xtensa; do
        url=${tool_url[$key]}
        digest=${tool_digest[$key]}
        archive="$root/${url##*/}"
        fetch "$url" "$archive" "$digest"
        if [[ ! -e "$root/$key" ]]; then
            draft=$(mktemp -d "$root/$key.XXXXXX")
            tar -xf "$archive" -C "$draft" --strip-components=1
            mv "$draft" "$root/$key"
        fi
    done
    {
        printf 'export IDF_PATH=%q\n' "$sdk"
        printf 'export IDF_TOOLS_PATH=%q\n' "$tools"
        printf 'export PATH=%q:"$PATH"\n' "$venv/bin:$root/xtensa-esp-elf/bin:$root/qemu-xtensa/bin"
    } > "$root/environment"
fi
printf 'export XPLAT_NATIVE_PYTHON=%q\n' "$venv/bin/python" >> "$root/environment"
printf 'Environment written to %s\n' "$root/environment"
