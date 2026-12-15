#!/bin/bash
# Compile the assembled user system and recovery policy with neverallows enabled.
hub=$(cd "$(dirname "$0")/../.." && pwd) || exit 1
cd "${SRC:-$HOME/android/lineage}" || exit 1
mkdir -p ~/scout_build || exit 1
export SCOUT_SCOUTDROP=true
python3 "$hub/tools/prepare_scout.py" "$PWD" --apply || exit 1
unset WITH_ADB_INSECURE SELINUX_IGNORE_NEVERALLOWS
if source build/envsetup.sh >/dev/null && breakfast scout user &&
   [[ "$(get_build_var TARGET_BUILD_VARIANT)" == user ]] &&
   [[ "$(get_build_var SELINUX_IGNORE_NEVERALLOWS)" != true ]] &&
   mka selinux_policy sepolicy_neverallows sepolicy.recovery > ~/scout_build/sepolicy.log 2>&1; then
  echo "USER POLICY OK"
else
  echo "USER POLICY FAILED"
  exit 1
fi
