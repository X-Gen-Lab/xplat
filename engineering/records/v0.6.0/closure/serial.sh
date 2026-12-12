#!/bin/bash
# Reserve a physical scheduler slot for model work before launching this
# script. Run compiler pools on a disjoint affinity mask. Keep the original
# repository test process, observer deadlines, assertions and tool identities.
set -euo pipefail
: "${MODEL_CPUS:?specify an exclusive Linux CPU list}"
: "${MODEL_LOCK:?supply a common lock path for all builders}"
exec 8>"$MODEL_LOCK"
flock -x 8
date -u '+%FT%TZ'
taskset --cpu-list "$MODEL_CPUS" bash -c '
    set -eu
    grep -E "^(Cpus_allowed_list|Mems_allowed_list)" /proc/self/status
    if [[ -e /sys/fs/cgroup/cpu.max ]]; then cat /sys/fs/cgroup/cpu.max; fi
    cat /proc/loadavg
    exec "$@"
' _ "$@"
date -u '+%FT%TZ'
