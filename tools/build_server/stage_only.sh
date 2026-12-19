#!/bin/bash
# Stage the already-built OTA + images (release.sh minus the rebuild).
set -e
hub=$(cd "$(dirname "$0")/../.." && pwd)
src=${SRC:-$HOME/android/lineage}
out=${OUT_DIR:-out}/target/product/scout
[[ "$out" = /* ]] || out="$src/$out"
python3 "$hub/tools/check_scout_product.py" "$src" "$out"
set -- "$out"/lineage-*-scout.zip; [[ $# == 1 && -f "$1" ]]; zip=$1
d=$HOME/release/gapps; mkdir -p "$d"; rm -f "$d"/lineage-*-scout*.zip "$d/SHA256SUMS"
f=$(basename "$zip"); cp "$zip" "$d/$f"
for p in boot init_boot vendor_boot dtbo vbmeta vendor_dlkm; do cp "$out/$p.img" "$d/"; done
cd "$d" && sha256sum "$f" boot.img init_boot.img vendor_boot.img dtbo.img vbmeta.img vendor_dlkm.img > SHA256SUMS
python3 "$hub/tools/verify_ota_images.py" "$d"
echo "$(date -u +%FT%TZ) RELEASE STAGED $f (scoutdrop)" >> ~/scout_build/BUILD_STATUS
