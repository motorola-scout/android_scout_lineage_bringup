#!/bin/bash
# Sync lineage_scout_taku into its own tree. The release tree is never updated.
set -euo pipefail

hub=$(cd "$(dirname "$0")/../.." && pwd)
src=${SRC:-$HOME/android/lineage-taku}
release=${RELEASE_SRC:-$HOME/android/lineage}

src=$(realpath -m "$src")
release=$(realpath -m "$release")
if [[ "$src/" == "$release/"* || "$release/" == "$src/"* ]]; then
  echo "Refusing to sync Taku into the release tree $release" >&2
  exit 1
fi

mkdir -p "$src"
reference=()
if [[ -d "$release" ]]; then
  reference=(--reference="$release")
  echo "Using repo --reference $release"
else
  echo "No release tree at $release; repo will not use --reference" >&2
fi

python3 "$hub/tools/taku/check_manifest.py"
python3 "$hub/tools/taku/check_contracts.py"

cd "$src"
if [[ ! -d .repo ]]; then
  repo init -u https://github.com/LineageOS/android.git -b lineage-24.0 --depth=1 --git-lfs --no-clone-bundle \
    "${reference[@]}"
fi
mkdir -p .repo/local_manifests
cp "$hub/manifest/scout.xml" .repo/local_manifests/scout.xml
cp "$hub/manifest/scout_taku.xml" .repo/local_manifests/scout_taku.xml
repo sync -c -d -j"${JOBS:-8}" --no-tags --optimized-fetch
for fork in device/motorola/scout frameworks/base packages/apps/Launcher3 packages/apps/Settings; do
  if [[ -f "$(git -C "$fork" rev-parse --git-dir)/shallow" ]]; then
    remote=$(git -C "$fork" remote | head -n1)
    git -C "$fork" fetch --deepen=32 "$remote" taku-on-scout --quiet || true
  fi
done
git -C vendor/motorola/scout lfs pull
python3 "$hub/tools/prepare_scout_taku.py" "$src" --apply
bash "$hub/tools/taku/integrate.sh"
