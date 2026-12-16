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

HEADERS = {'User-Agent': 'scout-taku-contracts', 'Accept': 'application/vnd.github+json'}


def _request(url, method='GET'):
    request = urllib.request.Request(url, headers=HEADERS, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status, response.read()


def resolve(repo, revision):
    if len(revision) != 40 or any(character not in '0123456789abcdef' for character in revision):
        raise SystemExit(f'{repo}: revision is not a full commit: {revision}')
    api = f'https://api.github.com/repos/{repo}/commits/{revision}'
    try:
        status, body = _request(api)
    except urllib.error.HTTPError as error:
        if error.code not in (403, 429):
            raise SystemExit(f'{repo}@{revision}: GitHub HTTP {error.code}') from error
        page = f'https://github.com/{repo}/commit/{revision}'
        try:
            status, _ = _request(page, method='GET')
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


def main():
    seen = []
    for row in commits():
        if row.get('pin') == 'skipped' or 'revision' not in row:
            continue
        key = (row['repo'], row['revision'])
        if key in seen:
            continue
        seen.append(key)
        resolve(*key)
        print(f'{row["repo"]}@{row["revision"][:12]} ok')
    print(f'{len(seen)} contract commits resolve')


if __name__ == '__main__':
    main()
