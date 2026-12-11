#!/usr/bin/env bash
# Linux x86-64 checks, shared by contributors and GitHub-hosted CI.
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$PWD/host/src${PYTHONPATH:+:$PYTHONPATH}"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
python3 --version
gcc -dumpmachine
gcc -dumpfullversion
make --version
openssl version

if [[ -n "${XPLAT_STYLE_BASE:-}" ]]; then
    python3 engineering/quality/style.py --base "$XPLAT_STYLE_BASE"
elif [[ -e .git ]]; then
    python3 engineering/quality/style.py --staged
else
    echo "Source archive without Git metadata; staged style check unavailable."
fi
python3 engineering/governance/github_plan.py --preview-file "$work/github-preview.md"
python3 engineering/quality/check_gates.py
if [[ -e .git ]]; then
    python3 engineering/governance/governance.py validate
fi
python3 engineering/governance/update_layouts.py --profile s3-idf-ota-v1 --verify-idf platform/ports/esp32s3/ota/partitions.csv

for run in first second; do
    python3 xplat.py configure --out-dir "$work/$run/host"
    python3 xplat.py package --locked --out-dir "$work/$run/host"
done
cmp "$work/first/host/host-demo.zip" "$work/second/host/host-demo.zip"

make -C platform/runtime BUILD="$work/runtime" test
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s tests/system/models/update -v

for run in first second; do
    python3 engineering/history/product.py --manifest examples/product-three-node.json \
        --out "$work/$run/three-board.zip"
done
cmp "$work/first/three-board.zip" "$work/second/three-board.zip"
cmp "$work/first/three-board.zip" engineering/records/product/robot-three-node.zip
sha256sum "$work/first/host/host-demo.zip" "$work/first/three-board.zip"
