#!/bin/bash
# Lane 3 committed Launcher3, Recents, and Settings branding behind SCOUT_TAKU.
# Those appliers must not run: the gate commits break their afterSha256 contracts.
# frameworks/base patches are Lane 2 commits. See docs/taku-on-scout.md.
set -euo pipefail

echo "taku-on-scout: apply-launcher-patches.py is a no-op"
echo "taku-on-scout: apply-recents-patches.py is a no-op"
echo "taku-on-scout: apply-product-branding.py is a no-op"
echo "taku-on-scout: bash, Permission, and Updater patches are applied by tools/prepare_scout_taku.py"
exit 0
