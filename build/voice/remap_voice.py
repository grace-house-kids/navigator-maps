#!/usr/bin/env python3
"""Rebuild voice.idx + voice.json for a newly built map, using the recordings already on the phone.

    python3 -I build/voice/remap_voice.py out/kentucky voice-clips.json

No audio needed (this is what the monthly cloud build runs). voice-clips.json (or .json.gz) is
written by build_voice.py / add_voice.py: the text of every recorded clip, in order, with byte offsets
running on across the voice files (voice.bin, voice-2.bin, … — "files" gives where each starts). Road names and
towns in the new map are linked to the clip with the same spoken text; new names get no clip (the
phone then says just "turn left" for them) until build_voice.py records them on the Mac.
"""
import array
import gzip
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_voice import phrases, spoken_road   # noqa: E402


def main():
    out, clips_file = sys.argv[1], sys.argv[2]
    opener = gzip.open if clips_file.endswith('.gz') else open
    with opener(clips_file, 'rt', encoding='utf-8') as fh:
        vc = json.load(fh)
    index = {t: i for i, t in enumerate(vc['texts'])}
    offsets = vc['offsets']
    files = vc.get('files') or [{'name': 'voice.bin', 'start': 0, 'first': 0}]

    with open(os.path.join(out, 'names.bin'), 'rb') as f:
        _, _, count = struct.unpack('<4sII', f.read(12))
        off = struct.unpack(f'<{count + 1}I', f.read(4 * (count + 1)))
        blob = f.read()
    labels = [blob[off[i]:off[i + 1]].decode('utf-8') for i in range(count)]
    places = json.load(open(os.path.join(out, 'places.json'), encoding='utf-8'))

    look = lambda t: index.get(t.strip(), -1) if t else -1
    phrase_clip = {p: index[p] for p in phrases() if p in index}
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from build_exits import say_texts
    ex = say_texts(out)
    phrase_clip.update({t: index[t] for t in ex if t in index})
    print(f'exits and signs: {sum(1 for t in ex if t in index):,} of {len(ex):,} have a recording')
    name_clip = [look(spoken_road(l)) for l in labels]
    place_clip = [look(p['n']) for p in places]

    # voice.idx v2: only the clips this map uses (a small table, whatever the size of the voice files),
    # each as (file, offset in that file, length); names, towns and phrases point into that table.
    #   '<4sIIIII' NAVV, 2, nClips, nNames, nPlaces, nFiles
    #   u32 need[nFiles]         bytes of each voice file this map reads (the phone checks its copies)
    #   u32 off[nClips]          offset in its file
    #   u32 fileLen[nClips]      file << 28 | length
    #   i32 nameClip[nNames], i32 placeClip[nPlaces]   (-1 = no recording)
    used = sorted({c for c in name_clip + place_clip if c >= 0} | set(phrase_clip.values()))
    local = {g: i for i, g in enumerate(used)}
    firsts = [fl['first'] for fl in files]
    need = [0] * len(files)
    off_l, fl_l = [], []
    for g in used:
        k = max(j for j, first in enumerate(firsts) if first <= g)
        o = offsets[g] - files[k]['start']; n = offsets[g + 1] - offsets[g]
        assert n < 1 << 28 and k < 16
        off_l.append(o); fl_l.append(k << 28 | n); need[k] = max(need[k], o + n)
    with open(os.path.join(out, 'voice.idx'), 'wb') as f:
        f.write(struct.pack('<4sIIIII', b'NAVV', 2, len(used), count, len(places), len(files)))
        array.array('I', need).tofile(f)
        array.array('I', off_l).tofile(f)
        array.array('I', fl_l).tofile(f)
        array.array('i', [local.get(c, -1) for c in name_clip]).tofile(f)
        array.array('i', [local.get(c, -1) for c in place_clip]).tofile(f)
    json.dump({'version': 2, 'voice': 'Samantha', 'files': [fl['name'] for fl in files],
               'phrases': {t: local[c] for t, c in phrase_clip.items()}},
              open(os.path.join(out, 'voice.json'), 'w'), separators=(',', ':'))
    named = sum(1 for l in labels if l)
    have = sum(1 for l, c in zip(labels, name_clip) if l and c >= 0)
    print(f'voice index: {have:,} of {named:,} road names have a recording, '
          f'{sum(1 for c in place_clip if c >= 0):,} of {len(places):,} towns')


if __name__ == '__main__':
    main()
