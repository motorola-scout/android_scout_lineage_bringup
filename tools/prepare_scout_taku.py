#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare the Taku variant. The release prepare path does not call this."""
import argparse
import sys
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB / 'tools'))
import prepare_scout  # noqa: E402
from taku.apply_unowned import apply_unowned  # noqa: E402
from taku.check_manifest import validate  # noqa: E402
from taku.apply_unowned import apply_updater_patches  # noqa: E402
from taku.contracts import branch_pins, by_path, exact_pins  # noqa: E402


def _require_exact(root, pins):
    for path, revision in pins.items():
        repo = root / path
        if not (repo / '.git').exists():
            raise SystemExit(f'{path}: missing checkout, sync the Taku manifest first')
        if prepare_scout.git(repo, 'status', '--porcelain', '--untracked-files=no'):
            raise SystemExit(f'{path}: tracked files changed, preserve local edits before preparing')
        head = prepare_scout.git(repo, 'rev-parse', 'HEAD')
        if head != revision:
            raise SystemExit(f'{path}: expected {revision}, found {head}')


def _require_heads(root):
    for path, row in branch_pins().items():
        repo = root / path
        if not (repo / '.git').exists():
            raise SystemExit(f'{path}: missing checkout, sync the Taku manifest first')
        head = prepare_scout.git(repo, 'rev-parse', 'HEAD')
        if head != row['head']:
            raise SystemExit(f'{path}: expected {row["head"]}, found {head}')


def prepare_taku(root, apply):
    manifest = validate()
    # vendor/taku stays at the pinned commit. The other exact pins are patched
    # and committed, so later runs are descendants of those commits.
    _require_exact(root, {'vendor/taku': exact_pins()['vendor/taku']})
    _require_heads(root)
    updater = by_path()['packages/apps/Updater']['revision']
    prepare_scout.prepare(
        root, apply,
        branch_overrides=set(manifest['branches']),
        replacements={'packages/apps/Updater': updater})
    apply_unowned(root / 'vendor/taku', root, apply)
    apply_updater_patches(root / 'vendor/taku', root, apply)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tree', type=Path)
    parser.add_argument('--apply', action='store_true',
                        help='commit missing release series and apply unowned Taku patches')
    args = parser.parse_args()
    prepare_taku(args.tree.resolve(), args.apply)
