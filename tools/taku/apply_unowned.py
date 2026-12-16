#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Apply Taku and Scout patches to upstream checkouts.

frameworks/base and Launcher3 are committed by lanes 2 and 3. external/bash and
packages/modules/Permission stay at the Taku contract commits, so the patch
bodies apply without new file hashes.
"""
import hashlib
import json
from pathlib import Path
import subprocess


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _git(repo, *args):
    result = subprocess.run(['git', '-C', str(repo), *args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise SystemExit(f'git {" ".join(args)} failed in {repo}: {detail}')
    return result.stdout.strip()


def _ancestor(repo, revision):
    result = subprocess.run(
        ['git', '-C', str(repo), 'merge-base', '--is-ancestor', revision, 'HEAD'],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return result.returncode == 0


def _commit(repo, files, label):
    paths = [entry['path'] for entry in files]
    _git(repo, 'add', '--', *paths)
    result = subprocess.run(
        ['git', '-C', str(repo), '-c', 'user.name=Scout Build',
         '-c', 'user.email=scout@localhost', 'commit', '-qm', f'Taku: apply {label}'],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise SystemExit(f'Could not commit {label}: {detail}')


def _apply_files(repo, patch, files, revision, apply, label):
    head = _git(repo, 'rev-parse', 'HEAD')
    if head != revision and not _ancestor(repo, revision):
        raise SystemExit(f'{label}: {revision} is not an ancestor of {head}')
    states = []
    for entry in files:
        path = repo / entry['path']
        if path.is_symlink():
            raise SystemExit(f'{label}: symlink target {entry["path"]}')
        current = _digest(path) if path.is_file() else None
        if current not in (entry['beforeSha256'], entry['afterSha256']):
            raise SystemExit(f'{label}: unexpected bytes in {entry["path"]}')
        states.append(current == entry['afterSha256'])
    if any(states) and not all(states):
        raise SystemExit(f'{label}: partially applied')
    # Reverse checks re-add upstream whitespace (including a gradient tag in
    # Updater). The digest checks above already require exact original bytes.
    if all(states):
        _git(repo, 'apply', '--reverse', '--check', '--whitespace=nowarn', str(patch))
        return 'present'
    if head != revision and not _ancestor(repo, revision):
        raise SystemExit(f'{label}: expected {revision}, found {head}')
    if not apply:
        return 'pending'
    _git(repo, 'apply', '--check', '--whitespace=error', str(patch))
    _git(repo, 'apply', '--whitespace=error', str(patch))
    for entry in files:
        if _digest(repo / entry['path']) != entry['afterSha256']:
            raise SystemExit(f'{label}: result differs for {entry["path"]}')
    _git(repo, 'apply', '--reverse', '--check', '--whitespace=nowarn', str(patch))
    _commit(repo, files, label)
    return 'applied'


def _load(taku_root):
    bash_dir = taku_root / 'image' / 'bash-getcwd'
    bash = json.loads((bash_dir / 'manifest.json').read_text())
    bash_patch = bash_dir / 'bash-getcwd.patch'
    if bash.get('schema') != 'taku.bash-getcwd-patch/1':
        raise SystemExit('Bash contract schema differs')
    if _digest(bash_patch) != bash['patchSha256']:
        raise SystemExit('Bash patch bytes differ from its manifest')
    home = json.loads((taku_root / 'image' / 'home' / 'manifest.json').read_text())
    permission = next(row for row in home['repositories']
                      if row['path'] == 'packages/modules/Permission')
    permission_patch = taku_root / 'image' / 'home' / permission['patch']
    if _digest(permission_patch) != permission['patchSha256']:
        raise SystemExit('Permission patch bytes differ from its manifest')
    return (
        (taku_root, 'external/bash', bash_patch, bash['files'], bash['upstreamCommit'],
         'external/bash'),
        (taku_root, 'packages/modules/Permission', permission_patch, permission['files'],
         permission['revision'], 'packages/modules/Permission'),
    )


def _reject_feed(repo):
    for needle in ('worker.taku.ai', 'motorola-scout/ota'):
        result = subprocess.run(
            ['git', '-C', str(repo), 'grep', '-n', '-I', needle],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode == 0:
            raise SystemExit(f'{repo} still contains {needle}')
        if result.returncode != 1:
            raise SystemExit(result.stderr.strip() or f'git grep failed in {repo}')


def apply_updater_patches(taku_root, source_root, apply):
    """Apply integrity, v12 branding and Scout stale-broadcast handling in order."""
    taku_root = Path(taku_root)
    source_root = Path(source_root)
    integrity = json.loads((taku_root / 'image/updater/manifest.json').read_text())
    integrity_patch = taku_root / 'image/updater' / integrity['patch']
    if integrity.get('upstreamCommit') is None or _digest(integrity_patch) != integrity['patchSha256']:
        raise SystemExit('Updater integrity patch bytes differ')
    branding = json.loads((taku_root / 'image/branding/manifest.json').read_text())
    updater = None
    for row in branding['repositories']:
        if row['repository'] == 'packages/apps/Settings':
            continue
        if row['repository'] != 'packages/apps/Updater':
            raise SystemExit('Unexpected branding repository ' + row['repository'])
        updater = row
    if updater is None:
        raise SystemExit('Branding manifest has no Updater patch')
    brand_patch = taku_root / 'image/branding' / updater['patch']
    if _digest(brand_patch) != updater['patchSha256']:
        raise SystemExit('Updater branding patch bytes differ')
    repo = source_root / 'packages/apps/Updater'
    # The Scout fix only touches UpdaterService, disjoint from both Taku
    # patches. Keep byte checks on the older pinned base and on repeat runs.
    scout_patch, = (Path(__file__).resolve().parents[2] /
                    'patches/lineage-24.0/packages_apps_Updater').glob('0001-*.patch')
    service = [{
        'path': 'app/src/main/java/org/lineageos/updater/controller/UpdaterService.java',
        'beforeSha256': '35efdade51abd2c654da941863a28c74554f317488e16e57daac7cda036c6e0a',
        'afterSha256': 'c35c20f2faa79d30c7cd66daa26b8df76cd261b7de0209ee64797b80f13779a4',
    }]
    # Branding updates two integrity outputs. On reruns their final bytes are
    # verified by the branding contract, so only check the remaining integrity
    # files here. The full integrity patch cannot reverse through branding.
    branded = {row['path']: row for row in updater['files']}
    integrity_files = integrity['files']
    overlaps = [row for row in integrity_files if row['path'] in branded]
    for row in overlaps:
        if row['afterSha256'] != branded[row['path']]['beforeSha256']:
            raise SystemExit('Updater patch chain mismatch: ' + row['path'])
    if overlaps and all((repo / row['path']).is_file() and
                        _digest(repo / row['path']) == branded[row['path']]['afterSha256']
                        for row in overlaps):
        for row in integrity_files:
            if row['path'] in branded:
                continue
            path = repo / row['path']
            if path.is_symlink() or not path.is_file() or _digest(path) != row['afterSha256']:
                raise SystemExit('Updater integrity output changed: ' + row['path'])
        integrity_files = None
    pending = []
    for label, patch, files, revision in (
            ('updater-download-integrity', integrity_patch, integrity_files,
             integrity['upstreamCommit']),
            ('updater-v12', brand_patch, updater['files'], updater['upstreamCommit']),
            ('scout-stale-status', scout_patch, service, integrity['upstreamCommit'])):
        if files is None:
            print(f'{label}: present (branded)')
            continue
        state = _apply_files(repo, patch, files, revision, apply, label)
        if state == 'pending':
            # Branding depends on integrity outputs. Its before-hashes cannot
            # be checked yet when inspecting a pristine checkout.
            if label == 'updater-download-integrity':
                raise SystemExit('Updater integrity pending, rerun with --apply')
            pending.append(label)
        else:
            print(f'{label}: {state}')
    if pending:
        raise SystemExit('Updater patches pending, rerun with --apply: ' + ', '.join(pending))
    _reject_feed(repo)


def apply_unowned(taku_root, source_root, apply):
    taku_root = Path(taku_root)
    source_root = Path(source_root)
    jobs = _load(taku_root)
    pending = []
    for _taku, repo_path, patch, files, revision, label in jobs:
        state = _apply_files(source_root / repo_path, patch, files, revision, apply, label)
        if state == 'pending':
            pending.append(label)
        else:
            print(f'{label}: {state}')
    if pending:
        raise SystemExit('Unowned Taku patches pending, rerun with --apply: ' +
                         ', '.join(pending))
