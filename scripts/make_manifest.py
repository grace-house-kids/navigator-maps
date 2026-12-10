#!/usr/bin/env python3
"""manifest.json for a built map folder: what the phone downloads and how it checks it.

    python3 scripts/make_manifest.py out/kentucky [sources/sources.json]

{"version": "2026-12-09", "built": ..., "sources": {...}, "voice_bin_size": N,
 "files": [{"name", "size", "sha256"}, ...]}
voice.bin itself isn't in the release (Mac-recorded, already on the phone); voice_bin_size is the
size the new voice.idx expects, so the phone can tell whether its voice.bin fits.
"""
import datetime
import hashlib
import json
import os
import struct
import sys

FILES = ['meta.json', 'graphp.bin', 'turns.bin', 'segp.bin', 'shapes.bin', 'names.bin', 'tiles.bin', 'tiles.idx', 'places.json',
         'streets.bin', 'housenums.bin', 'lanes.bin', 'lanes.json', 'exits.bin', 'exits.json', 'pois.bin', 'pois.json',
         'voice.idx', 'voice.json']
# The national backbone and the portal table joining it to this pack (when the build had a backbone).
BACKBONE = ['portals.bin'] + ['bb-' + f for f in ('meta.json', 'graphp.bin', 'segp.bin', 'shapes.bin', 'names.bin',
                                                  'tiles.bin', 'tiles.idx', 'places.json', 'exits.bin', 'exits.json', 'chp.bin', 'chedges.bin', 'chid.bin',
                                                  'voice.idx', 'voice.json')]


def main():
    args = sys.argv[1:]
    region = 'kentucky'; title = 'Kentucky'
    if '--region' in args:
        i = args.index('--region'); region = args[i + 1]; del args[i:i + 2]
        title = region.replace('-', ' ').title().replace('Of ', 'of ')
    out = args[0]
    sources = json.load(open(args[1])) if len(args) > 1 and os.path.exists(args[1]) else {}
    files = []
    # A state pack has its portal table; only the Kentucky pack carries the backbone itself.
    names = FILES + (['portals.bin'] if os.path.exists(os.path.join(out, 'portals.bin')) else [])
    if os.path.exists(os.path.join(out, 'bb-meta.json')):
        names += [f for f in BACKBONE if f != 'portals.bin']
    for name in names:
        p = os.path.join(out, name)
        h = hashlib.sha256()
        with open(p, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        files.append({'name': name, 'size': os.path.getsize(p), 'sha256': h.hexdigest()})
    voice_size = 0                  # voice.bin size the indexes expect (the longest one)
    for idx in ('voice.idx', 'bb-voice.idx'):
        if os.path.exists(os.path.join(out, idx)):
            with open(os.path.join(out, idx), 'rb') as f:
                _, _, nclips, _, _ = struct.unpack('<4sIIII', f.read(20))
                f.seek(20 + 4 * nclips)
                voice_size = max(voice_size, struct.unpack('<I', f.read(4))[0])
    meta = json.load(open(os.path.join(out, 'meta.json')))
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    manifest = {'version': now.strftime('%Y-%m-%d'), 'built': now.isoformat(timespec='seconds') + 'Z',
                'region': region, 'title': title, 'bounds': meta.get('bounds'), 'sources': sources, 'voice_bin_size': voice_size, 'files': files,
                'total_bytes': sum(f['size'] for f in files)}
    json.dump(manifest, open(os.path.join(out, 'manifest.json'), 'w'), indent=1)
    print(f"manifest: {len(files)} files, {manifest['total_bytes'] / 1e6:.0f} MB, version {manifest['version']}")


if __name__ == '__main__':
    main()
