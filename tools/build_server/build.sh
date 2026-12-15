#!/bin/bash
# Build the Scout user OTA. Use fixbuild.sh for the signed release.
sudo touch /var/lib/scout-keepalive || exit 1
trap 'sudo rm -f /var/lib/scout-keepalive' EXIT
hub=$(cd "$(dirname "$0")/../.." && pwd) || exit 1
cd "${SRC:-$HOME/android/lineage}" || exit 1
mkdir -p ~/scout_build || exit 1
export SCOUT_SCOUTDROP=true
python3 "$hub/tools/prepare_scout.py" "$PWD" --apply || exit 1
export USE_CCACHE=1 CCACHE_EXEC=/usr/bin/ccache
unset WITH_ADB_INSECURE
ccache -M 50G >/dev/null 2>&1 || true
source build/envsetup.sh || exit 1
echo "$(date -u +%FT%TZ) build started" > ~/scout_build/BUILD_STATUS
if breakfast scout user && mka -k bacon; then
  echo "$(date -u +%FT%TZ) BUILD OK" >> ~/scout_build/BUILD_STATUS
else
  echo "$(date -u +%FT%TZ) BUILD FAILED" >> ~/scout_build/BUILD_STATUS
  exit 1
fi
