#!/usr/bin/env bash
# Networked provisioning on a fresh runner. Only the bootstrap directory and CA are mounted.
set -euo pipefail
framework=${1:?zephyr or esp-idf}
runtime=${2:?new runtime directory}
[[ "$framework" == esp-idf || "$framework" == zephyr ]]
mkdir "$runtime"
image=ubuntu@sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486
docker run -i --rm \
    -v "$(realpath "$(dirname "$0")"):/provision/engineering/ci/ci:ro" \
    -v /etc/ssl/certs/ca-certificates.crt:/tmp/xplat-bootstrap-ca.pem:ro \
    "$image" bash -seu -o pipefail -- "$framework" <<'BOOTSTRAP' | tar -C "$runtime" --no-same-owner -xf -
{
    cd /provision/engineering/ci/ci
    bash ubuntu-snapshot.sh native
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
    sdk="/opt/xplat-sdk-$1"
    bash native-environment.sh "$1" "$sdk"
    if [[ "$1" == zephyr ]]; then
        git -C "$sdk/zephyr" fetch --depth=1 https://github.com/zephyrproject-rtos/zephyr.git tag v4.2.0
        test "$(git -C "$sdk/zephyr" rev-parse 'v4.2.0^{commit}')" = "$(git -C "$sdk/zephyr" rev-parse HEAD)"
    fi
} >&2
# Do not import root's home, job state or download caches into the offline phase.
tar -C / --exclude='*/python-archives' --exclude='*/__pycache__' --exclude='opt/xplat-sdk-esp-idf/xtensa-esp-elf-14.2.0_20241119-x86_64-linux-gnu.tar.xz' \
    --exclude='opt/xplat-sdk-esp-idf/qemu-xtensa-softmmu-esp_develop_9.0.0_20240606-x86_64-linux-gnu.tar.xz' --exclude='opt/xplat-sdk-esp-idf/esp-idf-v5.4.2.zip' -cf - usr opt etc/ld.so.cache
BOOTSTRAP
