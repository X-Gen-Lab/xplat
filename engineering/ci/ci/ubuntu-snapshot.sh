#!/usr/bin/env bash
# Install exact packages from the Ubuntu snapshot used by the release builders.
set -euo pipefail

profile=${1:?choose native, rebuild-first or rebuild-second}
case "$profile" in
  rebuild-first|rebuild-second)
    packages=(
      git ca-certificates make gcc libc6-dev python3 python3-yaml python3-coverage
      python3-build python3-pip python3-setuptools python3-wheel python3-venv jq gcc-avr avr-libc
      gcc-arm-none-eabi libnewlib-dev gcc-riscv64-unknown-elf sdcc sdcc-libraries sdcc-ucsim libsimavr-dev libelf-dev
      curl libicu74 libglib2.0-0t64 libfontconfig1
    )
    if [[ "$profile" == rebuild-first ]]; then
      # The zero-skip workstation suite exercises a failed GDB connection without a board.
      packages+=(g++ cmake gdb pandoc graphviz clang-format-14 openssl python3-jsonschema)
    fi
    ;;
  native|native-zephyr)
    packages=(
      git ca-certificates curl gcc g++ libc6-dev make unzip xz-utils
      libbz2-1.0 libexpat1 libffi8 liblzma5 libreadline8t64 libsqlite3-0 libssl3t64 zlib1g
      libslirp0 libsdl2-2.0-0
    )
    if [[ "$profile" == native-zephyr ]]; then
        packages+=(gcc-arm-none-eabi libnewlib-arm-none-eabi libstdc++-arm-none-eabi-dev device-tree-compiler
                   libicu74 libglib2.0-0t64 libfontconfig1)
    fi
    ;;
  *) printf 'unknown Ubuntu toolchain profile %s\n' "$profile" >&2; exit 2 ;;
esac

# Share the package selection with hosted runners without changing their APT sources.
if [[ "${2:-}" == --print-packages ]]; then
  printf '%s\n' "${packages[@]}"
  exit 0
fi

export DEBIAN_FRONTEND=noninteractive

cat > /etc/apt/sources.list.d/ubuntu.sources <<'SOURCES'
Types: deb
URIs: https://snapshot.ubuntu.com/ubuntu/20261201T000000Z/
Suites: noble noble-updates noble-security
Components: main universe
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
Check-Valid-Until: no
SOURCES
opts=(-o Acquire::https::CaInfo=/tmp/xplat-bootstrap-ca.pem -o Acquire::Retries=3)
# A transient HTTP 503 can make update exit zero with empty package indexes.
# Retry the same signed snapshot. Never resolve packages from a newer archive.
for delay in 0 3 8 15; do
  sleep "$delay"
  if apt-get "${opts[@]}" -o APT::Update::Error-Mode=any update -qq; then break; fi
  if [[ "$delay" == 15 ]]; then exit 1; fi
done
# The signed snapshot chooses each package and SHA-256. Fetch its exact bytes concurrently.
apt-get "${opts[@]}" -o Acquire::ForceHash=SHA256 --print-uris -qq -y --no-install-recommends install "${packages[@]}" > /tmp/xplat-apt-uris
awk '$1 ~ /^.https:/ {gsub(/\047/, "", $1); print $1, $2, $4}' /tmp/xplat-apt-uris |
  xargs -r -n3 -P8 bash -ceu '
    uri=$1 file=$2 digest=$3
    [[ "$uri" == https://snapshot.ubuntu.com/ubuntu/*/pool/* && "$file" == *.deb && "$file" != */* ]]
    [[ "$digest" =~ ^SHA256:[a-fA-F0-9]{64}$ ]]
    target="/var/cache/apt/archives/$file"
    helper=(/usr/lib/apt/apt-helper -o Acquire::https::CaInfo=/tmp/xplat-bootstrap-ca.pem -o Acquire::https::Timeout=15)
    mirror="https://azure.archive.ubuntu.com/ubuntu/pool/${uri#*/pool/}"
    if "${helper[@]}" download-file "$mirror" "$target" "$digest"; then exit 0; fi
    # A superseded file may live only in the snapshot; HTTP 5xx can be transient.
    for delay in 0 2 5 10; do
      sleep "$delay"
      if "${helper[@]}" -o Acquire::Retries=2 download-file "$uri" "$target" "$digest"; then exit 0; fi
    done
    "${helper[@]}" download-file "https://launchpad.net/ubuntu/+archive/primary/+files/${uri##*/}" "$target" "$digest"
  ' _
apt-get "${opts[@]}" --no-download -y --no-install-recommends install "${packages[@]}"
