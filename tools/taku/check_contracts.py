#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Resolve every contract commit against GitHub."""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

HUB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HUB / 'tools'))
from taku.contracts import commits  # noqa: E402

API_HEADERS = {'User-Agent': 'scout-taku-contracts', 'Accept': 'application/vnd.github+json'}
PAGE_HEADERS = {'User-Agent': 'scout-taku-contracts', 'Accept': 'text/html'}


def _request(url, method='GET', headers=None):
    request = urllib.request.Request(url, headers=headers or API_HEADERS, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status, response.read()


def resolve(repo, revision):
    if len(revision) != 40 or any(character not in '0123456789abcdef' for character in revision):
        raise SystemExit(f'{repo}: revision is not a full commit: {revision}')
    api = f'https://api.github.com/repos/{repo}/commits/{revision}'
    try:
        status, body = _request(api)
    except urllib.error.HTTPError as error:
        if error.code not in (403, 406, 429):
            raise SystemExit(f'{repo}@{revision}: GitHub HTTP {error.code}') from error
        page = f'https://github.com/{repo}/commit/{revision}'
        try:
            status, _ = _request(page, method='GET', headers=PAGE_HEADERS)
        except urllib.error.HTTPError as page_error:
            raise SystemExit(f'{repo}@{revision}: GitHub HTTP {page_error.code}') from page_error
        if status != 200:
            raise SystemExit(f'{repo}@{revision}: GitHub status {status}')
        return
    if status != 200:
        raise SystemExit(f'{repo}@{revision}: GitHub status {status}')
    payload = json.loads(body.decode())
    if payload.get('sha') != revision:
        raise SystemExit(f'{repo}@{revision}: GitHub returned {payload.get("sha")}')


def on_branch(repo, revision, branch):
    # identical: the pin is the tip. ahead: the branch has later commits and
    # the pin is still an ancestor, which is what repo sync of that SHA needs.
    api = f'https://api.github.com/repos/{repo}/compare/{revision}...{branch}'
    try:
        status, body = _request(api)
    except urllib.error.HTTPError as error:
        if error.code in (403, 406, 429):
            print(f'{repo}: could not compare {revision[:12]} to {branch} (HTTP {error.code})')
            return
        raise SystemExit(f'{repo}@{revision[:12]} vs {branch}: GitHub HTTP {error.code}') from error
    if status != 200:
        raise SystemExit(f'{repo}@{revision[:12]} vs {branch}: GitHub status {status}')
    state = json.loads(body.decode()).get('status')
    if state not in ('identical', 'ahead'):
        raise SystemExit(f'{repo}@{revision[:12]} is {state} relative to {branch}')
    if state == 'ahead':
        print(f'{repo}: {branch} has moved past {revision[:12]}; sync stays on the pin')


def main():
    seen = []
    for row in commits():
        if row.get('pin') == 'skipped' or 'revision' not in row:
            continue
        key = (row['repo'], row['revision'])
        if key not in seen:
            seen.append(key)
            resolve(*key)
            print(f'{row["repo"]}@{row["revision"][:12]} ok')
        head = row.get('head')
        if not head:
            continue
        resolve(row['repo'], head)
        print(f'{row["repo"]}@{head[:12]} ok')
        on_branch(row['repo'], head, row.get('branch', 'taku-on-scout'))
    print(f'{len(seen)} contract commits resolve')


if __name__ == '__main__':
    main()
