#!/bin/bash
# Build lineage_scout_taku on the Scout build server.
# The release flow is tools/build_server/pipeline.sh. This hub has no candidate.sh.
# Do not call release.sh or publish_release.sh. Do not write ~/release/gapps.
#
# Signing and patch parity alone do not prove data or rollback compatibility.
set -euo pipefail

case "$*" in
  "") preflight=false ;;
  --preflight) preflight=true ;;
  *) echo "Usage: $0 [--preflight]" >&2; exit 2 ;;
esac

hub=$(cd "$(dirname "$0")/../.." && pwd)
export SRC="${SRC:-$HOME/android/lineage-taku}"
export RELEASE_SRC="${RELEASE_SRC:-$HOME/android/lineage}"
export SCOUT_TAKU=true
export SCOUT_TAKU_AUDIO="${SCOUT_TAKU_AUDIO:-false}"
export SCOUT_TAKU_IME="${SCOUT_TAKU_IME:-false}"
export SCOUT_SCOUTDROP="${SCOUT_SCOUTDROP:-true}"
export BUILD_USERNAME=bhupendra BUILD_HOSTNAME=scout-build
unset WITH_ADB_INSECURE SELINUX_IGNORE_NEVERALLOWS PLATFORM_SECURITY_PATCH
unset SCOUT_CSOT_HDR OUT_DIR OUT_DIR_COMMON_BASE ANDROID_BUILD_TOP
SRC=$(realpath -m "$SRC")
RELEASE_SRC=$(realpath -m "$RELEASE_SRC")
for flag in "$SCOUT_TAKU_AUDIO" "$SCOUT_TAKU_IME"; do
  [[ "$flag" == true || "$flag" == false ]] || { echo "Expected true or false" >&2; exit 2; }
done

parent=$(dirname "$SRC")
mkdir -p "$parent"
free_bytes=$(df -B1 --output=avail "$parent" | tail -n 1 | tr -d ' ')
if [[ -d "$SRC/.repo" ]]; then
  need_gb=${SCOUT_TAKU_MIN_FREE_GB:-20}
else
  # --reference shares git objects. The working tree is still a full checkout.
  need_gb=${SCOUT_TAKU_MIN_FREE_GB:-120}
fi
free_gb=$((free_bytes / 1024 / 1024 / 1024))
echo "Free space on $parent: ${free_gb} GiB (need ${need_gb} GiB before sync)"
if (( free_bytes < need_gb * 1024 * 1024 * 1024 )); then
  echo "Not enough free disk for $SRC. Set SCOUT_TAKU_MIN_FREE_GB to override." >&2
  exit 1
fi
if [[ ! -f "$RELEASE_SRC/vendor/lineage-priv/keys/releasekey.pk8" ||
      ! -f "$RELEASE_SRC/vendor/lineage-priv/keys/keys.mk" ]]; then
  echo "Scout release keys are missing under $RELEASE_SRC/vendor/lineage-priv" >&2
  exit 1
fi

bash "$hub/tools/taku/sync.sh"
fetch_args=()
if [[ "$SCOUT_TAKU_AUDIO" == true ]]; then
  fetch_args+=(--audio)
fi
if [[ "$SCOUT_TAKU_IME" == true ]]; then
  fetch_args+=(--ime)
fi
python3 "$hub/tools/taku/fetch_inputs.py" "$SRC/vendor/taku" "${fetch_args[@]}"
cd "$SRC"

product=device/motorola/scout/lineage_scout_taku.mk
prop=device/motorola/scout/taku/product.prop
if [[ ! -f "$product" || ! -f "$prop" ]]; then
  echo "Lane 4's product files are missing ($product, $prop)." >&2
  echo "They live in android_device_motorola_scout branch taku-on-scout." >&2
  exit 1
fi
grep -F 'vendor/taku/image/core/taku-core.mk' "$product" >/dev/null
grep -F 'packages/apps/Launcher3/scout-taku/overlay' "$product" >/dev/null
grep -F 'packages/apps/Settings/scout-taku/overlay' "$product" >/dev/null
grep -F 'lineage.updater.uri=http://127.0.0.1:9/scout-taku-no-ota' "$prop" >/dev/null
# Comments in taku/product.prop name the feeds they refuse. Only assignments count.
if grep -E '^[^#]*worker[.]taku[.]ai|^[^#]*motorola-scout/ota' "$prop" "$product" >/dev/null; then
  echo "Taku product still names a public OTA server" >&2
  exit 1
fi
keys="$SRC/vendor/lineage-priv"
linked=false
keepalive=false
cleanup() {
  if $linked && [[ -L "$keys" && "$(readlink "$keys")" == "$RELEASE_SRC/vendor/lineage-priv" ]]; then
    unlink "$keys"
  fi
  if $keepalive; then sudo rm -f /var/lib/scout-keepalive; fi
}
trap cleanup EXIT
if [[ -e "$keys" || -L "$keys" ]]; then
  if [[ ! "$keys" -ef "$RELEASE_SRC/vendor/lineage-priv" ]]; then
    echo "Unexpected signing directory at $keys" >&2
    exit 1
  fi
else
  ln -s "$RELEASE_SRC/vendor/lineage-priv" "$keys"
  linked=true
fi

release=$(sed -n 's/^aosp_target_release=//p' vendor/lineage/vars/aosp_target_release)
[[ "$release" == cp2a ]]
# Android shell functions read optional variables without defaults.
set +u
# shellcheck disable=SC1091
source build/envsetup.sh
lunch "lineage_scout_taku-${release}-userdebug"
if [[ "$(get_build_var TARGET_PRODUCT)" != lineage_scout_taku ||
      "$(get_build_var PRODUCT_NOT_DEBUGGABLE_IN_USERDEBUG)" != true ||
      "$(get_build_var TARGET_BUILD_VARIANT)" != userdebug ||
      "$(get_build_var DEFAULT_SYSTEM_DEV_CERTIFICATE)" != vendor/lineage-priv/keys/releasekey ||
      "$(get_build_var PLATFORM_SECURITY_PATCH)" != 2026-12-01 ||
      "$(get_build_var VENDOR_SECURITY_PATCH)" != 2026-10-01 ]]; then
  echo "Expected userdebug, the Scout release key, platform patch 2026-12-01, and vendor patch 2026-10-01." >&2
  exit 1
fi
packages=" $(get_build_var PRODUCT_PACKAGES) "
policy=" $(get_build_var SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS) "
props=" $(get_build_var PRODUCT_SYSTEM_EXT_PROPERTIES) "
for module in TakuAgent TakuAssistant taku-appkit-native-tools FrameworksResScoutTaku SystemUIResScoutTaku; do
  [[ "$packages" == *" $module "* ]] || { echo "Missing $module" >&2; exit 1; }
done
for pair in "TakuAudioEngine:$SCOUT_TAKU_AUDIO" "TakuInputMethod:$SCOUT_TAKU_IME"; do
  present=false
  if [[ "$packages" == *" ${pair%:*} "* ]]; then present=true; fi
  [[ "$present" == "${pair#*:}" ]] || { echo "Unexpected package selection: $pair" >&2; exit 1; }
done
if [[ "$policy" != *" device/motorola/scout/sepolicy/taku/private "* ||
      "$policy" == *" vendor/taku/image/"* ||
      "$props" != *" ro.scout.taku=true "* ||
      "$props" != *" ro.taku.home.package=org.agentos.agent "* ]]; then
  echo "Unexpected Scout Taku policy or HOME configuration" >&2
  exit 1
fi
echo "Scout Taku product configuration verified."
if $preflight; then exit 0; fi
if [[ ! -e /var/lib/scout-keepalive ]]; then
  sudo touch /var/lib/scout-keepalive
  keepalive=true
fi
mka bacon
