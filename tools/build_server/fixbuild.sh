#!/bin/bash
# Build the signed Scout user OTA using the existing release key configuration.
sudo touch /var/lib/scout-keepalive || exit 1
trap 'sudo rm -f /var/lib/scout-keepalive' EXIT
hub=$(cd "$(dirname "$0")/../.." && pwd) || exit 1
cd "${SRC:-$HOME/android/lineage}" || exit 1
mkdir -p ~/scout_build || exit 1
export SCOUT_SCOUTDROP=true
python3 "$hub/tools/prepare_scout.py" "$PWD" --apply || exit 1
export BUILD_USERNAME=bhupendra BUILD_HOSTNAME=scout-build
export USE_CCACHE=1 CCACHE_EXEC=/usr/bin/ccache
unset WITH_ADB_INSECURE SELINUX_IGNORE_NEVERALLOWS
source build/envsetup.sh && breakfast scout user || exit 1
if [[ "$(get_build_var TARGET_BUILD_VARIANT)" != user ||
      "$(get_build_var DEFAULT_SYSTEM_DEV_CERTIFICATE)" != vendor/lineage-priv/keys/releasekey ||
      "$(get_build_var SELINUX_IGNORE_NEVERALLOWS)" == true ]]; then
  echo "Expected a user build with the Scout release certificate and SELinux neverallows" >&2
  exit 1
fi
OUT=$(get_build_var PRODUCT_OUT) || exit 1
[[ -n "$OUT" ]] || exit 1
echo "$(date -u +%FT%TZ) fixbuild started" >> ~/scout_build/BUILD_STATUS
if m installclean && rm -f "$OUT"/lineage-*-scout.zip && mka bacon target-files-package; then
  shopt -s nullglob
  zips=("$OUT"/lineage-*-scout.zip)
  if [[ ${#zips[@]} == 1 ]]; then
    python3 "$hub/tools/check_scout_product.py" "$PWD" "$OUT" || exit 1
    repo manifest -r -o "$OUT/scout-resolved.xml" || exit 1
    echo "$(date -u +%FT%TZ) fixbuild OK $(basename "${zips[0]}")" >> ~/scout_build/BUILD_STATUS
    exit 0
  fi
fi
echo "$(date -u +%FT%TZ) fixbuild FAILED" >> ~/scout_build/BUILD_STATUS
exit 1
