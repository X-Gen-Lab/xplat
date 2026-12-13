#!/bin/sh
set -eu
cd "$(dirname "$0")"
archive="../../../platform/dependencies/cache/FreeRTOS-Kernel-V11.1.0.tar.gz"
printf '%s  %s\n' 31e570365bc3feb7fbbfa36b93cbc4e2da22f4d02801a1b1513b0f25594f1cea "$archive" | sha256sum -c -
parent=${1:-build}
mkdir -p "$parent"
if [ -e "$parent/FreeRTOS-Kernel" ]; then
    echo 'Destination exists. Use a fresh checkout to restore the pinned kernel.' >&2
    exit 1
fi
stage=$(mktemp -d "$parent/kernel.XXXXXX")
trap 'rm -rf "$stage"' EXIT
tar -xzf "$archive" --strip-components=1 -C "$stage"
mv -T "$stage" "$parent/FreeRTOS-Kernel"
