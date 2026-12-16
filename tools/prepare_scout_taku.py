#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare the Taku variant. The release prepare path does not call this."""
import argparse
import subprocess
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


def fetch_ancestors(root):
    """Fetch bounded history only when a shallow fork cannot prove its Scout base."""
    for path, row in branch_pins().items():
        repo = root / path
        if prepare_scout.git(repo, 'rev-parse', '--is-shallow-repository') != 'true':
            continue
        check = ['git', '-C', repo, 'merge-base', '--is-ancestor', row['revision'], 'HEAD']
        if subprocess.run(check, stderr=subprocess.DEVNULL).returncode:
            prepare_scout.git(repo, 'fetch', '--no-tags', '--deepen=32', 'scout', row['head'])
            subprocess.run(check, check=True)


def prepare_taku(root, apply, fetch=False):
    manifest = validate()
    # vendor/taku stays at the pinned commit. The other exact pins are patched
    # and committed, so later runs are descendants of those commits.
    _require_exact(root, {'vendor/taku': exact_pins()['vendor/taku']})
    _require_heads(root)
    if fetch:
        fetch_ancestors(root)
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
    parser.add_argument('--fetch-ancestors', action='store_true',
                        help='deepen shallow Taku forks missing their Scout base')
    args = parser.parse_args()
    prepare_taku(args.tree.resolve(), args.apply, args.fetch_ancestors)
