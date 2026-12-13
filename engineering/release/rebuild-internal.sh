#!/usr/bin/env bash
# Rebuild one internal candidate in a new detached clone on the offline Linux station.
set -euo pipefail
if (( $# != 3 && $# != 4 )); then
    echo "usage: $0 NEW_WORKDIR STATION_ROOT PINNED_WHEEL_CACHE [REFERENCE_CANDIDATE]" >&2
    exit 2
fi
root=$(realpath "$(dirname "$0")/../..")
work=$(realpath -m "$1")
station=$(realpath "$2")
wheels=$(realpath "$3")
reference=
if (( $# == 4 )); then
    reference=$(realpath "$4")
fi
case "$work/" in
    "$root/"*|"$station/"*) echo "use independent candidate storage" >&2; exit 2 ;;
esac
mkdir "$work"
revision=$(git -C "$root" rev-parse HEAD)
git clone -q --no-local --no-checkout "$root" "$work/src"
git -C "$work/src" checkout -q --detach "$revision"
unshare -Ur -m -n /usr/bin/env -i PATH=/usr/bin:/bin \
    bash -seu -o pipefail -- "$work" "$station" "$wheels" "$reference" <<'OFFLINE'
work=$1
station=$2
wheels=$3
reference=$4
umask 022
test "$(readlink /proc/self/ns/mnt)" != "$(readlink /proc/1/ns/mnt)"
mount --make-rprivate /
mount --bind "$station" "$station"
mount -o remount,bind,ro "$station"
mount --bind "$station/libs/cache" /etc/ld.so.cache
mkdir "$work"/{home,sdks}
mount --bind "$work/home" /root
export LC_ALL=C.UTF-8 TZ=UTC PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONHASHSEED=0
export PATH="$station/py312/bin:$station/renode_1.17.1-portable:$station/python/clang_format/data/bin:/opt/gcc-arm-none-eabi-10.3-2021.10/bin:$station/tools/usr/bin:/usr/bin:/bin"
export HOME="$work/home" XPLAT_SDK_HOME="$work/sdks" CMAKE_BUILD_PARALLEL_LEVEL=4
cd "$work/src"
git rev-parse HEAD
cat /proc/net/dev
SOURCE_DATE_EPOCH=$(git show -s --format=%ct HEAD)
export SOURCE_DATE_EPOCH
PIP_FIND_LINKS="$wheels" bash engineering/ci/ci/release-python.sh "$work/pack" "$work/pincache"
common=(--inputs "$station" --pack-python "$work/pack/bin/python")
if [[ -n $reference ]]; then
    python3 engineering/release/internal_candidate.py --check-environment "$reference" "${common[@]}"
fi
cp -a "$station/cache" "$work/cache"
for sdk in stm32cube-g0@1.6.3 stm32cube-g4@1.6.3 stm32cube-h7@1.13.1; do
    python3 xplat.py sdk install "$sdk" --offline --cache "$work/cache"
    python3 xplat.py sdk verify "$sdk"
done
python3 xplat.py sdk install esp-idf@5.5.6 --from "$station/idf5.5.6-runtime" --in-place
python3 xplat.py sdk verify esp-idf@5.5.6
mount --bind "$work" "$station/noble/tmp"
mount --rbind /dev "$station/noble/dev"
/usr/sbin/chroot "$station/noble" /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 HOME=/tmp/home \
    PYTHONDONTWRITEBYTECODE=1 /bin/bash -ec 'cd /tmp/src && python3 engineering/documentation/build_docs.py --out /tmp/docs'
cp -a "$station/robot-cache" "$work/registry"
python3 engineering/ci/ci/replay-stm32-robot.py --registry "$work/registry" --out "$work/fleet"
common+=(--docs "$work/docs" --fleet "$work/fleet")
python3 engineering/release/internal_candidate.py --out "$work/rc" "${common[@]}"
(cd "$work/rc" && sha256sum -c SHA256SUMS)
if [[ -n $reference ]]; then
    diff -qr "$reference" "$work/rc"
fi
git status -sb
OFFLINE
