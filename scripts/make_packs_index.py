#!/usr/bin/env python3
"""packs.json: every map pack the phone can download (Options → Map packs), from the releases'
manifests. Published as the 'packs' release.

    python3 scripts/make_packs_index.py packs.json

{"built": ..., "packs": [{"region", "title", "version", "built", "bytes", "bounds", "tag"}, ...]}
tag = the release to download from ("latest" for the Kentucky region, else pack-<state>).
"""
import datetime
import json
import os
import subprocess
import sys
import tempfile


def gh(*args):
    return subprocess.run(['gh', *args], check=True, capture_output=True, text=True).stdout


def main():
    out = sys.argv[1]
    tags = json.loads(gh('release', 'list', '--limit', '200', '--json', 'tagName,isLatest'))
    packs = []
    with tempfile.TemporaryDirectory() as tmp:
        for t in tags:
            tag = t['tagName']
            if not (tag.startswith('pack-') or t['isLatest']):
                continue
            d = os.path.join(tmp, tag)
            os.makedirs(d)
            try:
                gh('release', 'download', tag, '-D', d, '-p', 'manifest.json')
            except subprocess.CalledProcessError:
                continue
            m = json.load(open(os.path.join(d, 'manifest.json')))
            packs.append({'region': m.get('region', 'kentucky'), 'title': m.get('title', 'Kentucky'),
                          'version': m['version'], 'built': m['built'], 'bytes': m['total_bytes'],
                          'bounds': m.get('bounds'), 'tag': 'latest' if t['isLatest'] else tag})
    packs.sort(key=lambda p: (p['region'] != 'kentucky', p['title']))
    json.dump({'built': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'), 'packs': packs},
              open(out, 'w'), indent=1)
    print(f'packs.json: {len(packs)} packs, {sum(p["bytes"] for p in packs) / 1e9:.1f} GB')


if __name__ == '__main__':
    main()
