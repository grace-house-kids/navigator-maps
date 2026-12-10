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
                                                  'tiles.bin', 'tiles.idx', 'places.json', 'exits.bin', 'exits.json', 'chp.bin', 'chedges.bin', 'chid.bin')]


def main():
    out = sys.argv[1]
    sources = json.load(open(sys.argv[2])) if len(sys.argv) > 2 and os.path.exists(sys.argv[2]) else {}
    files = []
    names = FILES + (BACKBONE if os.path.exists(os.path.join(out, 'portals.bin')) else [])
    for name in names:
        p = os.path.join(out, name)
        h = hashlib.sha256()
        with open(p, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        files.append({'name': name, 'size': os.path.getsize(p), 'sha256': h.hexdigest()})
    with open(os.path.join(out, 'voice.idx'), 'rb') as f:
        _, _, nclips, _, _ = struct.unpack('<4sIIII', f.read(20))
        f.seek(20 + 4 * nclips)
        voice_size = struct.unpack('<I', f.read(4))[0]
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    manifest = {'version': now.strftime('%Y-%m-%d'), 'built': now.isoformat(timespec='seconds') + 'Z',
                'region': 'kentucky', 'sources': sources, 'voice_bin_size': voice_size, 'files': files,
                'total_bytes': sum(f['size'] for f in files)}
    json.dump(manifest, open(os.path.join(out, 'manifest.json'), 'w'), indent=1)
    print(f"manifest: {len(files)} files, {manifest['total_bytes'] / 1e6:.0f} MB, version {manifest['version']}")


if __name__ == '__main__':
    main()
