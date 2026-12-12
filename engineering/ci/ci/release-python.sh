#!/usr/bin/env bash
# Prepare the release-only packaging interpreter from pinned wheels.
set -euo pipefail
venv=$(realpath -m "${1:?set a new packaging venv directory}")
archives=$(realpath -m "${2:?set a pinned wheel cache directory}")
here=$(cd "$(dirname "$0")" && pwd)
lock="$here/release-python.txt"
if [[ -e "$venv" || -L "$venv" ]]; then
    printf 'Release packaging environment already exists: %s\n' "$venv" >&2
    exit 1
fi

python3 -I "$here/native-python-inputs.py" --cache "$archives" "$lock"
python3 -m venv --without-pip "$venv"
bootstrap=$(awk '/^pip==/ { n=split($NF, path, "/"); print path[n] }' "$lock")
export PIP_CONFIG_FILE=/dev/null PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# Start pip from its already verified wheel, so provisioning does not run the
# distribution pip. Install into the new environment even for the bootstrap wheel.
PYTHONPATH="$archives/$bootstrap" "$venv/bin/python" -m pip install --no-index --no-cache-dir \
    --ignore-installed --no-deps --only-binary=:all: --require-hashes --find-links "$archives" -r "$lock"
"$venv/bin/python" -I -m pip check
"$venv/bin/python" -I "$here/native-python-inputs.py" --verify-installed "$lock"
