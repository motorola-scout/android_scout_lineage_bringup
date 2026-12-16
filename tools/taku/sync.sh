#!/bin/bash
# Sync lineage_scout_taku into its own tree. The release tree is never updated.
set -euo pipefail

hub=$(cd "$(dirname "$0")/../.." && pwd)
src=${SRC:-$HOME/android/lineage-taku}
release=${RELEASE_SRC:-$HOME/android/lineage}

mkdir -p "$src"
if [[ -d "$release" && "$(realpath "$src")" == "$(realpath "$release")" ]]; then
  echo "Refusing to sync Taku into the release tree $release" >&2
  exit 1
fi

python3 "$hub/tools/taku/check_manifest.py"
python3 "$hub/tools/taku/check_contracts.py"

cd "$src"
if [[ ! -d .repo ]]; then
  repo init -u https://github.com/LineageOS/android.git -b lineage-24.0 --git-lfs --no-clone-bundle
fi
mkdir -p .repo/local_manifests
cp "$hub/manifest/scout.xml" .repo/local_manifests/scout.xml
cp "$hub/manifest/scout_taku.xml" .repo/local_manifests/scout_taku.xml
repo sync -c -d -j"${JOBS:-8}" --no-tags --optimized-fetch
git -C vendor/motorola/scout lfs pull
python3 "$hub/tools/prepare_scout_taku.py" "$src" --apply
bash "$hub/tools/taku/integrate.sh"
