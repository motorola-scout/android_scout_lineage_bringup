# SPDX-License-Identifier: Apache-2.0
"""Load taku/contracts.json. The manifest and the prepare step both use it."""
import json
from pathlib import Path

HUB = Path(__file__).resolve().parents[2]
CONTRACTS = HUB / 'taku' / 'contracts.json'


def load():
    document = json.loads(CONTRACTS.read_text())
    if document.get('schema') != 'scout.taku-contracts/1':
        raise SystemExit(f'Unknown contract schema in {CONTRACTS}')
    if len(document.get('scripts') or []) != 10:
        raise SystemExit('Expected the ten Taku integration scripts')
    return document


def commits(document=None):
    document = load() if document is None else document
    rows = document['commits']
    if not rows:
        raise SystemExit('Contract commit list is empty')
    return rows


def by_path(document=None):
    return {row['path']: row for row in commits(document) if 'path' in row}


def exact_pins(document=None):
    return {row['path']: row['revision'] for row in commits(document)
            if row.get('pin') == 'exact'}


def branch_pins(document=None):
    return {row['path']: row for row in commits(document) if row.get('pin') == 'ancestor'}
