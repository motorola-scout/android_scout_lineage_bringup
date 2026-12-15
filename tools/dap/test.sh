#!/bin/bash
# Apply the AudioFlinger head-tracking series and test the screen-relative stage.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
series="$root/patches/lineage-24.0/frameworks_av"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git -C "$work" init -q
git -C "$work" apply --include='services/audioflinger/DapPoseForwarder.cpp' \
    "$series/0001-AudioFlinger-forward-routed-A2DP-head-pose-to-Dolby-.patch"
git -C "$work" apply "$series/0007-AudioFlinger-wake-the-stereo-DAP-worker-on-head-pose.patch"
# The pinned fork already contains 0001 and 0007. Use the release selection
# for everything after that so a missing stage patch fails this test.
"${PYTHON:-python3}" -B - "$root" "$work" <<'PY'
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(sys.argv[1]) / 'tools'))
from prepare_scout import patches_for

subprocess.run(['git', '-C', sys.argv[2], 'apply', *patches_for('frameworks/av')], check=True)
PY
diff -q "$work/services/audioflinger/DapStage.h" "$root/tools/dap/DapStage.h"
"${CXX:-g++}" -std=c++20 -O2 -Wall -Wextra -Werror \
    -isystem "${EIGEN_INCLUDE_DIR:-/usr/include/eigen3}" \
    -I "$root/tools/dap/stub" \
    -I "$work/services/audioflinger" \
    "$root/tools/dap/test_stage.cpp" -o "$work/stage_test"
"$work/stage_test"
echo "frameworks_av head-tracking series applies; stage tests passed"
