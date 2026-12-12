#!/usr/bin/env bash
# The caller decides whether to use a fresh directory or cache just the pinned tarball.
set -euo pipefail
archive="$1"
if [[ ! -e "$archive" ]]; then
    curl -fsSL --retry 3 --output "$archive" https://github.com/renode/renode/releases/download/v1.17.1/renode-1.17.1.linux-portable.tar.gz
fi
[[ -f "$archive" && ! -L "$archive" ]]
echo "ac94177678f0ad8f76f0a95bb1b8ad666b448d9a71545b1a06c80b3a847f8d9c  $archive" | sha256sum -c -
tar -xzf "$archive" -C "$RUNNER_TEMP"
echo "$RUNNER_TEMP/renode_1.17.1-portable" >> "$GITHUB_PATH"
