#!/bin/bash
# Stage the already-built OTA + images (release.sh minus the rebuild).
set -e
out=$HOME/android/lineage/out/target/product/scout
set -- "$out"/lineage-*-scout.zip; [[ $# == 1 && -f "$1" ]]; zip=$1
d=$HOME/release/gapps; mkdir -p "$d"; rm -f "$d"/lineage-*-scout*.zip "$d/SHA256SUMS"
f=$(basename "$zip"); cp "$zip" "$d/$f"
for p in boot init_boot vendor_boot dtbo vbmeta vendor_dlkm; do cp "$out/$p.img" "$d/"; done
cd "$d" && sha256sum "$f" boot.img init_boot.img vendor_boot.img dtbo.img vbmeta.img vendor_dlkm.img > SHA256SUMS
echo "$(date -u +%FT%TZ) RELEASE STAGED $f (scoutdrop)" >> ~/scout_build/BUILD_STATUS
