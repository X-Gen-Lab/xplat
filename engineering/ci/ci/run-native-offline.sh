#!/usr/bin/env bash
# Run only the model build, never the online provisioning phase or a signing step.
set -euo pipefail
runtime=$(realpath -e "${1:?provisioned runtime}")
source_dir=$(realpath -e "${2:?credential-free clone}")
out=$(realpath -e "${3:?dedicated output directory}")
shift 3
image=ubuntu@sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486
[[ $(id -u) != 0 && -d "$source_dir/.git" && -d "$out" && $# -gt 0 ]]
for path in "$runtime" "$source_dir" "$out"; do
    [[ "$path" != / && "$path" != *,* ]]
done
[[ "$out/" != "$runtime/"* && "$out/" != "$source_dir/"* ]]
[[ "$runtime/" != "$out/"* && "$source_dir/" != "$out/"* ]]
# No job environment, writable tool cache, home, workspace parent or Docker socket is shared.
exec docker run --pull=never --rm --network none --read-only --cap-drop ALL \
    --security-opt no-new-privileges --user "$(id -u):$(id -g)" \
    --tmpfs /tmp:rw,nosuid,nodev,exec,mode=1777,size=4g \
    --mount "type=bind,src=$runtime/usr,dst=/usr,readonly" \
    --mount "type=bind,src=$runtime/opt,dst=/opt,readonly" \
    --mount "type=bind,src=$runtime/opt,dst=/relocated,readonly" \
    --mount "type=bind,src=$runtime/etc/ld.so.cache,dst=/etc/ld.so.cache,readonly" \
    --mount "type=bind,src=$source_dir,dst=/src,readonly" \
    --mount "type=bind,src=$out,dst=/out" -w /src \
    -e HOME=/tmp/home -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONNOUSERSITE=1 \
    -e PIP_NO_INDEX=1 -e PIP_NO_CACHE_DIR=1 -e PIP_DISABLE_PIP_VERSION_CHECK=1 \
    "$image" bash -euc '
        mkdir -m 700 "$HOME"
        test "$(id -u)" != 0
        test ! -w /opt
        test ! -w /src
        test ! -w /usr
        test ! -w /relocated
        test -w /out
        test ! -e /var/run/docker.sock
        test "$(ls /sys/class/net)" = lo
        grep -Eq "^CapEff:[[:space:]]+0+$" /proc/self/status
        grep -Eq "^NoNewPrivs:[[:space:]]+1$" /proc/self/status
        revision=$(git rev-parse HEAD)
        printf "offline uid=%s net=lo caps=0 no-new-privileges=1 ro=src,opt,usr rev=%s\n" "$(id -u)" "$revision"
        exec "$@"
    ' offline "$@"
