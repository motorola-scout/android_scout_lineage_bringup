#!/usr/bin/env python3
"""Prepare the pinned Scout projects without touching unrelated local changes."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET

HUB = Path(__file__).resolve().parents[1]
PATCHES = HUB / 'patches/lineage-24.0'
# Earlier AV and base patches plus Launcher3 and MediaTek already ship in the forks.
SERIES = {
    'external/noto-fonts': (1, 1),
    'frameworks/av': (13, 13),
    'frameworks/base': (15, 17),
    'frameworks/native': (1, 3),
    'hardware/google/pixel': (1, 1),
    'hardware/lineage/interfaces': (1, 1),
    'hardware/motorola': (1, 1),
    'lineage-sdk': (1, 3),
    'packages/apps/Dialer': (1, 1),
    'packages/apps/Updater': (1, 1),
    'packages/modules/Bluetooth': (1, 5),
}


def git(repo, *args, **env):
    return subprocess.check_output(
        ['git', '-C', repo, *args], text=True, env={**os.environ, **env}).strip()


def expected_tree(repo, revision, patches):
    # Compute the exact result without changing the developer's index or HEAD.
    with tempfile.TemporaryDirectory() as tmp:
        env = {'GIT_INDEX_FILE': str(Path(tmp) / 'index')}
        git(repo, 'read-tree', revision, **env)
        git(repo, 'apply', '--cached', *patches, **env)
        return git(repo, 'write-tree', '--missing-ok', **env)


def file_hash(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(chunk)
    return digest.hexdigest()


def series_patches(path):
    first, last = SERIES[path]
    folder = PATCHES / path.replace('/', '_')
    patches = []
    for n in range(first, last + 1):
        patch, = folder.glob(f'{n:04d}-*.patch')
        patches.append(str(patch))
    return patches


def _require_branch_series(repo, path, revision, head):
    # taku-on-scout owns this project. The hub series must already be a
    # commit on that branch, with the same tree prepare would produce.
    first, last = SERIES[path]
    if head == revision:
        raise SystemExit(
            f'{path}: taku-on-scout is still {revision}. Commit hub patches '
            f'{first:04d}-{last:04d} on that branch before preparing.')
    target = expected_tree(repo, revision, series_patches(path))
    trees = set(git(repo, 'log', '--format=%T', f'{revision}..{head}').split())
    if target not in trees:
        raise SystemExit(
            f'{path}: hub patch tree {target} is not reachable from HEAD. '
            f'Commit patches {first:04d}-{last:04d} unchanged, then add later commits.')


def verify_vendor(vendor):
    # The worktree can appear clean even if it only contains LFS pointers.
    for line in (vendor / '.gitattributes').read_text().splitlines():
        if 'filter=lfs' not in line:
            continue
        path = line.split()[0]
        pointer = git(vendor, 'show', 'HEAD:' + path)
        digest = pointer.split('oid sha256:')[1].split()[0]
        with (vendor / path).open('rb') as f:
            if file_hash(f) != digest:
                raise SystemExit(f'{path}: missing or invalid LFS object, run git lfs pull')
    subprocess.run(['sha256sum', '--quiet', '-c', 'SHA256SUMS'],
                   cwd=vendor / 'scoutdrop', check=True)


def prepare(root, apply, branch_overrides=None, replacements=None):
    # branch_overrides are taku-on-scout checkouts. replacements are Scout pins
    # the Taku manifest swaps for a different commit. The release path passes
    # neither, so scout.xml behavior is unchanged.
    branch_overrides = set(branch_overrides or ())
    replacements = dict(replacements or {})
    manifest = ET.parse(HUB / 'manifest/scout.xml')
    pins = {item.attrib['path']: item.attrib['revision']
            for item in manifest.getroot() if item.tag in ('project', 'extend-project')}
    if SERIES.keys() - pins.keys():
        raise SystemExit('Patch target missing from manifest')
    unknown = (branch_overrides | set(replacements)) - pins.keys()
    if unknown:
        raise SystemExit('Override missing from manifest: ' + ', '.join(sorted(unknown)))
    if branch_overrides & set(replacements):
        raise SystemExit('A project cannot be both a branch override and a replacement')
    pending = []
    for path, revision in pins.items():
        repo = root / path
        if not (repo / '.git').exists():
            raise SystemExit(f'{path}: missing checkout, sync the Scout manifest first')
        if git(repo, 'status', '--porcelain', '--untracked-files=no'):
            raise SystemExit(f'{path}: tracked files changed, preserve local edits before preparing')
        head = git(repo, 'rev-parse', 'HEAD')
        if path in replacements:
            expected = replacements[path]
            if head != expected:
                try:
                    git(repo, 'merge-base', '--is-ancestor', expected, 'HEAD')
                except subprocess.CalledProcessError as error:
                    raise SystemExit(
                        f'{path}: expected {expected} or a descendant, found {head}') from error
            continue
        if path in branch_overrides:
            try:
                git(repo, 'merge-base', '--is-ancestor', revision, 'HEAD')
            except subprocess.CalledProcessError as error:
                raise SystemExit(
                    f'{path}: Scout pin {revision} is not an ancestor of {head}. '
                    'Branch taku-on-scout from that pin.') from error
            if path in SERIES:
                _require_branch_series(repo, path, revision, head)
            continue
        if path in SERIES:
            patches = series_patches(path)
            target = expected_tree(repo, revision, patches)
            if head == revision:
                # expected_tree applied the series in order. A plain --check
                # tests later hunks against the original checkout instead.
                # Check the final fast-forward for local file conflicts.
                git(repo, 'read-tree', '--dry-run', '-m', '-u', revision, target)
                pending.append((repo, patches, target, revision))
                continue
            if (git(repo, 'rev-parse', 'HEAD^') == revision and
                    git(repo, 'rev-parse', 'HEAD^{tree}') == target):
                continue
        if head != revision:
            raise SystemExit(f'{path}: expected {revision}, found {head}. Sync the pinned manifest.')
    verify_vendor(root / 'vendor/motorola/scout')
    if pending and not apply:
        raise SystemExit('Patches pending, rerun with --apply: ' +
                         ', '.join(str(r.relative_to(root)) for r, _, _, _ in pending))
    for repo, patches, target, parent in pending:
        stamp = git(repo, 'show', '-s', '--format=%cI', parent)
        commit = git(repo, '-c', 'user.name=Scout Build', '-c', 'user.email=scout@localhost',
                     'commit-tree', target, '-p', parent,
                     '-m', 'Scout: apply ' + repo.relative_to(root).as_posix() + ' release patches',
                     '-m', '\n'.join(Path(p).name for p in patches),
                     GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
        if git(repo, 'rev-parse', 'HEAD') != parent:
            raise SystemExit(f'{repo}: checkout changed during preparation')
        git(repo, 'merge', '--ff-only', commit)
        print(f'{repo.relative_to(root)}: applied {len(patches)} patches')
    print(f'Scout: {len(pins)} pinned projects, {len(SERIES)} patch targets verified')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tree', type=Path)
    parser.add_argument('--apply', action='store_true', help='commit missing series on clean pins')
    args = parser.parse_args()
    prepare(args.tree.resolve(), args.apply)
