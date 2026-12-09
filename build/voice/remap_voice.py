#!/usr/bin/env python3
"""Rebuild voice.idx + voice.json for a newly built map, using the recordings already on the phone.

    python3 -I build/voice/remap_voice.py out/kentucky voice-clips.json

No audio needed (this is what the monthly cloud build runs). voice-clips.json is written by
build_voice.py: the text of every clip in voice.bin, in order, with byte offsets. Road names and
towns in the new map are linked to the clip with the same spoken text; new names get no clip (the
phone then says just "turn left" for them) until build_voice.py records them on the Mac.
"""
import array
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_voice import phrases, spoken_road   # noqa: E402


def main():
    out, clips_file = sys.argv[1], sys.argv[2]
    vc = json.load(open(clips_file, encoding='utf-8'))
    index = {t: i for i, t in enumerate(vc['texts'])}
    offsets = vc['offsets']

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

    with open(os.path.join(out, 'voice.idx'), 'wb') as f:
        f.write(struct.pack('<4sIIII', b'NAVV', 1, len(offsets) - 1, count, len(places)))
        array.array('I', offsets).tofile(f)
        array.array('i', name_clip).tofile(f)
        array.array('i', place_clip).tofile(f)
    json.dump({'version': 1, 'voice': 'Samantha', 'phrases': phrase_clip},
              open(os.path.join(out, 'voice.json'), 'w'), separators=(',', ':'))
    named = sum(1 for l in labels if l)
    have = sum(1 for l, c in zip(labels, name_clip) if l and c >= 0)
    print(f'voice index: {have:,} of {named:,} road names have a recording, '
          f'{sum(1 for c in place_clip if c >= 0):,} of {len(places):,} towns')


if __name__ == '__main__':
    main()
