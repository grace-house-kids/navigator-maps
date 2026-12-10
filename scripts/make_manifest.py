#!/usr/bin/env python3
"""manifest.json for a built map folder: what the phone downloads and how it checks it.

    python3 scripts/make_manifest.py out/kentucky [sources/sources.json]

{"version": "2026-12-09", "built": ..., "sources": {...}, "voice_files": {"voice.bin": N, ...},
 "files": [{"name", "size", "sha256"}, ...]}
The voice files (voice.bin, voice-2.bin, …) aren't in the release (Mac-recorded, copied to the phone
over USB); voice_files is how many bytes of each the new indexes read, so a mismatch is easy to spot.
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


def voice_files(out):
    """Bytes of each voice file (voice.bin, voice-2.bin, …) that this folder's voice indexes read."""
    voice_need = {}
    for base in ('voice', 'bb-voice'):
        idx = os.path.join(out, base + '.idx')
        if not os.path.exists(idx):
            continue
        with open(idx, 'rb') as f:
            _, ver, nclips, _, _ = struct.unpack('<4sIIII', f.read(20))
            if ver >= 2:
                nfiles, = struct.unpack('<I', f.read(4))
                need = struct.unpack(f'<{nfiles}I', f.read(4 * nfiles))
                names = json.load(open(os.path.join(out, base + '.json')))['files']
            else:
                f.seek(20 + 4 * nclips)
                need = struct.unpack('<I', f.read(4)); names = ['voice.bin']
        for n, b in zip(names, need):
            if b:                               # files this map never reads are left out
                voice_need[n] = max(voice_need.get(n, 0), b)
    return voice_need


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
    voice_need = voice_files(out)
    meta = json.load(open(os.path.join(out, 'meta.json')))
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    manifest = {'version': now.strftime('%Y-%m-%d'), 'built': now.isoformat(timespec='seconds') + 'Z',
                'region': region, 'title': title, 'bounds': meta.get('bounds'), 'sources': sources, 'voice_files': voice_need, 'files': files,
                'total_bytes': sum(f['size'] for f in files)}
    json.dump(manifest, open(os.path.join(out, 'manifest.json'), 'w'), indent=1)
    print(f"manifest: {len(files)} files, {manifest['total_bytes'] / 1e6:.0f} MB, version {manifest['version']}")


if __name__ == '__main__':
    main()
