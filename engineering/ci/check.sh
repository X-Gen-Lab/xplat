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
python3 host/packaging/xplat_dist.py
python3 engineering/quality/check_architecture.py
if [[ -e .git ]]; then
    python3 engineering/governance/governance.py validate
    python3 engineering/quality/tree_metrics.py b0ef8a23e7c1f065dd5cad66f29ed3aeddc1af54 \
        --verify engineering/records/v0.7.0/baseline-tree.json
fi
python3 engineering/governance/update_layouts.py --profile s3-idf-ota-v1 --verify-idf examples/native/esp32s3-ota/partitions.csv

for run in first second; do
    out="$work/$run/host"
    project=examples/getting-started/project.json
    python3 xplat.py configure --project "$project" --out-dir "$out"
    python3 xplat.py test --project "$project" --locked --out-dir "$out"
    python3 xplat.py verify --require-test --out-dir "$out"
    python3 xplat.py package --project "$project" --locked --out-dir "$out"
    python3 xplat.py verify --require-test --out-dir "$out"
done
cmp "$work/first/host/current/host-demo.zip" "$work/second/host/current/host-demo.zip"
sha256sum "$work/first/host/current/host-demo.zip"

make -C tests/device/runtime BUILD="$work/runtime" test
python3 engineering/quality/test_discovery.py -s tests -t . -v
python3 engineering/quality/test_discovery.py -s tests/system/models/update -v
python3 engineering/history/recovery.py regressions
