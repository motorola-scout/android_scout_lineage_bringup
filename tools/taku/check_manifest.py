#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check scout.xml and scout_taku.xml merge the way repo will load them."""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HUB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HUB / 'tools'))
from taku.contracts import branch_pins, exact_pins  # noqa: E402

SCOUT = HUB / 'manifest' / 'scout.xml'
TAKU = HUB / 'manifest' / 'scout_taku.xml'
ALLOWED = {'project', 'extend-project', 'remove-project', 'remote', 'include'}


def _children(path):
    root = ET.parse(path).getroot()
    if root.tag != 'manifest':
        raise SystemExit(f'{path.name}: root is {root.tag}, expected manifest')
    unknown = {item.tag for item in root} - ALLOWED
    if unknown:
        raise SystemExit(f'{path.name}: unsupported tags {sorted(unknown)}')
    return list(root)


def _projects(elements):
    projects = {}
    for item in elements:
        if item.tag not in ('project', 'extend-project'):
            continue
        path = item.attrib['path']
        if path in projects:
            raise SystemExit(f'Duplicate path in scout.xml: {path}')
        projects[path] = item.attrib['name']
    return projects


def validate():
    if 'taku' in SCOUT.read_text().lower():
        raise SystemExit('manifest/scout.xml mentions Taku; the release manifest must stay unchanged')
    scout = _projects(_children(SCOUT))
    taku = _children(TAKU)
    open_removes = {}
    branches = {}
    exact = {}
    for item in taku:
        if item.tag == 'remote':
            raise SystemExit('scout_taku.xml must reuse remotes from the Lineage and Scout manifests')
        if item.tag == 'remove-project':
            name = item.attrib['name']
            matches = [path for path, project in scout.items() if project == name]
            if len(matches) != 1:
                raise SystemExit(f'remove-project {name} matches {matches}')
            if name in open_removes:
                raise SystemExit(f'Duplicate remove-project {name}')
            open_removes[name] = matches[0]
            continue
        if item.tag == 'project':
            path = item.attrib['path']
            name = item.attrib['name']
            if name in open_removes:
                if open_removes[name] != path:
                    raise SystemExit(f'{name} removed {open_removes[name]} but returned as {path}')
                revision = item.attrib.get('revision', '')
                if item.attrib.get('remote') == 'github' and len(revision) == 40:
                    del open_removes[name]
                    exact[path] = revision
                    continue
                if item.attrib.get('remote') != 'scout':
                    raise SystemExit(f'{path} must use the scout remote or a pinned github commit')
                head = branch_pins().get(path, {}).get('head', '')
                if len(head) != 40 or revision != head:
                    raise SystemExit(f'{path} revision must be the pinned taku-on-scout head {head}')
                if item.attrib.get('upstream') != 'refs/heads/taku-on-scout':
                    raise SystemExit(f'{path} upstream must be refs/heads/taku-on-scout')
                del open_removes[name]
                branches[path] = name
                continue
            if path != 'vendor/taku':
                raise SystemExit(f'{path} is not a removed Scout project and is not vendor/taku')
            if item.attrib.get('remote') != 'github' or name != 'Taku-OS/taku-os':
                raise SystemExit('vendor/taku must be github.com/Taku-OS/taku-os')
            exact[path] = item.attrib['revision']
            continue
        if item.tag == 'extend-project':
            path = item.attrib['path']
            if path in scout:
                raise SystemExit(f'extend-project {path} fights a project already in scout.xml')
            if len(item.attrib.get('revision', '')) != 40:
                raise SystemExit(f'{path} extend revision must be a full commit')
            exact[path] = item.attrib['revision']
            continue
        raise SystemExit(f'Unsupported tag {item.tag}')
    if open_removes:
        raise SystemExit(f'Removed projects were not added back: {sorted(open_removes)}')
    if set(branches) != set(branch_pins()):
        raise SystemExit(
            f'Branch paths {sorted(branches)} != contract {sorted(branch_pins())}')
    contract_exact = exact_pins()
    if exact != contract_exact:
        raise SystemExit(f'Manifest exact pins {exact} != contract {contract_exact}')
    scout_revisions = {
        item.attrib['path']: item.attrib['revision']
        for item in _children(SCOUT) if item.tag in ('project', 'extend-project')}
    for path, row in branch_pins().items():
        if scout_revisions.get(path) != row['revision']:
            raise SystemExit(f'{path}: scout.xml pin differs from the contract ancestor')
    from taku.contracts import commits
    for row in commits():
        if row.get('pin') != 'unchanged':
            continue
        if scout_revisions.get(row['path']) != row['revision']:
            raise SystemExit(f'{row["path"]} drifted from the contract')
        if row['path'] in branches or row['path'] in exact:
            raise SystemExit(f'{row["path"]} is pinned by scout.xml and must stay there')
    return {'branches': branches, 'exact': exact}


if __name__ == '__main__':
    result = validate()
    print(f'Scout Taku manifest: {len(result["branches"])} branch pins, '
          f'{len(result["exact"])} exact pins')
