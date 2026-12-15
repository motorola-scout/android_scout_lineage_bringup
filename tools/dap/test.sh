#!/bin/bash
# Apply the AudioFlinger head-tracking series and test the screen-relative stage.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
series="$root/patches/lineage-24.0/frameworks_av"
work=$(mktemp -d)
git -C "$work" init -q
git -C "$work" apply --include='services/audioflinger/DapPoseForwarder.cpp' \
    "$series/0001-AudioFlinger-forward-routed-A2DP-head-pose-to-Dolby-.patch"
git -C "$work" apply "$series/0007-AudioFlinger-wake-the-stereo-DAP-worker-on-head-pose.patch"
git -C "$work" apply "$series/0013-AudioFlinger-bounded-DAP-prediction.patch"
git -C "$work" apply "$series/0014-AudioFlinger-anchor-Dolby-pose-to-the-phone.patch"
diff -q "$work/services/audioflinger/DapStage.h" "$root/tools/dap/DapStage.h"
g++ -std=c++20 -O2 -Wall -Wextra -Werror \
    -I/usr/include/eigen3 \
    -I"$root/tools/dap/stub" \
    -I"$work/services/audioflinger" \
    "$root/tools/dap/test_stage.cpp" -o "$work/stage_test"
"$work/stage_test"
echo "frameworks_av head-tracking series applies; stage tests passed"
