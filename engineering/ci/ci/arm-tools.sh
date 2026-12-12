#!/usr/bin/env bash
# Prepare the Noble amd64 packages, checking every restored archive before installation.
set -euo pipefail
cache=$(realpath -m "$1")
manifest="$(dirname "$0")/arm-tools.sha256"
packages=()
mkdir -p "$cache"
while read -r digest path; do
    file="$cache/$(basename "$path")"
    if [[ ! -e "$file" ]]; then
        curl --proto '=https' -fsSL --retry 2 "https://archive.ubuntu.com/ubuntu/$path" -o "$file" ||
            curl --proto '=https' -fsSL --retry 2 "https://azure.archive.ubuntu.com/ubuntu/$path" -o "$file"
    fi
    [[ -f "$file" && ! -L "$file" ]]
    printf '%s  %s\n' "$digest" "$file" | sha256sum -c -
    packages+=("$file")
done < "$manifest"
case "$2" in
    fetch) exit 0 ;;
    install) ;;
    *) exit 2 ;;
esac
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends "${packages[@]}" python3-jsonschema
arm-none-eabi-gcc -dumpfullversion
