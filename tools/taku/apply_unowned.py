#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Apply the two Taku patches whose repos are not Scout forks.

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
    if all(states):
        _git(repo, 'apply', '--reverse', '--check', '--whitespace=error', str(patch))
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
    _git(repo, 'apply', '--reverse', '--check', '--whitespace=error', str(patch))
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
    """Integrity, then v12 branding. Settings branding stays on Lane 3's branch."""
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
    pending = []
    for label, patch, files, revision in (
            ('updater-download-integrity', integrity_patch, integrity['files'],
             integrity['upstreamCommit']),
            ('updater-v12', brand_patch, updater['files'], updater['upstreamCommit'])):
        state = _apply_files(repo, patch, files, revision, apply, label)
        if state == 'pending':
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
