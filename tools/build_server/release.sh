#!/bin/bash
# Build the Scout user OTA and stage its matching images for qualification.
set -e
hub=$(cd "$(dirname "$0")/../.." && pwd)
bash "$(dirname "$0")/fixbuild.sh"
out=${OUT_DIR:-out}
out="$out/target/product/scout"
[[ "$out" = /* ]] || out="${SRC:-$HOME/android/lineage}/$out"
set -- "$out"/lineage-*-scout.zip
[[ $# == 1 && -f "$1" ]]
zip=$1
release_dir="$HOME/release/gapps"
mkdir -p "$release_dir"
rm -f "$release_dir"/lineage-*-scout*.zip "$release_dir/SHA256SUMS"
filename=$(basename "$zip")
cp "$zip" "$release_dir/$filename"
cp "$out/scout-resolved.xml" "$release_dir/"
for partition in boot init_boot vendor_boot dtbo vbmeta; do
  cp "$out/$partition.img" "$release_dir/"
done
(
  cd "$release_dir"
  sha256sum "$filename" boot.img init_boot.img vendor_boot.img dtbo.img vbmeta.img > SHA256SUMS
)
python3 "$hub/tools/verify_ota_images.py" "$release_dir"
echo "$(date -u +%FT%TZ) RELEASE STAGED $filename" >> ~/scout_build/BUILD_STATUS
