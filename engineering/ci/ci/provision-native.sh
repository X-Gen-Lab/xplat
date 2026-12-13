#!/usr/bin/env bash
# Networked provisioning on a fresh runner. Only the bootstrap directory and CA are mounted.
set -euo pipefail
framework=${1:?zephyr or esp-idf}
runtime=${2:?new runtime directory}
[[ "$framework" == esp-idf || "$framework" == zephyr ]]
mkdir "$runtime"
image=ubuntu@sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486
docker run -i --rm --tmpfs /opt:rw,exec,nosuid,nodev,size=6g \
    -v "$(realpath "$(dirname "$0")"):/provision/engineering/ci/ci:ro" \
    -v /etc/ssl/certs/ca-certificates.crt:/tmp/xplat-bootstrap-ca.pem:ro \
    "$image" bash -seu -o pipefail -- "$framework" <<'BOOTSTRAP' | tar -C "$runtime" --no-same-owner -xf -
{
    cd /provision/engineering/ci/ci
    if [[ "$1" == zephyr ]]; then
        bash ubuntu-snapshot.sh native-zephyr
        # The read-only offline mount contains /usr, not Debian's /etc/alternatives.
        for link in /usr/lib/arm-none-eabi/{include,lib}; do
            if [[ -L "$link" ]]; then
                real=$(realpath -e "$link")
                [[ "$real" == /usr/* ]]
                ln -sfn "$real" "$link"
            fi
        done
    else
        bash ubuntu-snapshot.sh native
    fi
    export CURL_CA_BUNDLE=/tmp/xplat-bootstrap-ca.pem GIT_SSL_CAINFO=/tmp/xplat-bootstrap-ca.pem
    python=/opt/xplat-python312
    mkdir "$python"
    curl -fsSL --retry 3 --proto '=https' --proto-redir '=https' \
        https://github.com/actions/python-versions/releases/download/3.12.16-40260402378/python-3.12.16-linux-24.04-x64.tar.gz \
        -o /tmp/python.tar.gz
    echo 'dec61ed20cd3e71143f1642ef9966945dea8ae4f3e96b306205a710da4f2191a  /tmp/python.tar.gz' | sha256sum --check
    tar -C "$python" -xzf /tmp/python.tar.gz
    echo "$python/lib" > /etc/ld.so.conf.d/xplat-native-python.conf
    ldconfig
    export PATH="$python/bin:$PATH"
    python3 -I -c 'import sys; assert sys.version_info[:3] == (3, 12, 16)'
    python3 -I native-python-inputs.py --cache /opt/xplat-release-archives release-python.txt
    sdk="/opt/xplat-sdk-$1"
    bash native-environment.sh "$1" "$sdk"
    if [[ "$1" == zephyr ]]; then
        git -C "$sdk/zephyr" fetch --depth=1 https://github.com/zephyrproject-rtos/zephyr.git tag v4.2.0
        test "$(git -C "$sdk/zephyr" rev-parse 'v4.2.0^{commit}')" = "$(git -C "$sdk/zephyr" rev-parse HEAD)"
    fi
} >&2
# Do not import root's home, job state or download caches into the offline phase.
case "$1" in
    zephyr) inputs=(opt/xplat-sdk-zephyr/zephyr) ;;
    esp-idf) inputs=(opt/xplat-sdk-esp-idf/{esp-idf-v5.4.2,xtensa-esp-elf,qemu-xtensa,tools}) ;;
esac
tar --exclude='*/python-archives' --exclude='*/__pycache__' -cf - -C / usr etc/ld.so.cache \
    opt/xplat-python312 opt/xplat-release-archives "opt/xplat-sdk-$1/environment" "opt/xplat-sdk-$1/venv" "${inputs[@]}"
BOOTSTRAP

if [[ "$framework" == zephyr ]]; then
    # Install the same pinned model runner inside the offline tool mount.
    RUNNER_TEMP="$runtime/opt" GITHUB_PATH=/dev/null bash "$(dirname "$0")/renode.sh" "$runtime/renode.tar.gz"
    # Use the same SDK catalog for local and hosted provisioning. Only archives enter the offline runner.
    PYTHONPATH="$(realpath "$(dirname "$0")/../../../host/src")" python3 - "$runtime/opt/xplat-zephyr-modules" <<'PYTHON'
from pathlib import Path
import sys
from xplat_engine.model.sdk_manifest import read_catalog
from xplat_engine.workspace.sdk_sources import cache_sources
cache_sources(read_catalog()["zephyr-stm32@4.2.0"], Path(sys.argv[1]), offline=False, repair=False)
PYTHON
fi
