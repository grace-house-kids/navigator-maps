#!/usr/bin/env python3
"""Spoken names for another map (a state pack, or the national backbone): record the road names,
towns and sign texts it needs that aren't recorded yet, add them to the END of the voice file, and
write that map's voice index.

    python3 -I build/voice/add_voice.py out/region <map folder> [--jobs 8] [--prefix bb-]

out/region holds the master voice.bin (the phone's copy is a byte-for-byte prefix: only the new tail
needs copying) and voice-clips.json (clip texts in voice.bin order; also kept in the navigator-maps
repo so the monthly cloud builds index the new clips). The map folder needs names.bin and places.json
(exits.json optional); its voice.idx/voice.json (or <prefix>voice.idx/json) are written there.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from build_voice import record, spoken_road   # noqa: E402
import remap_voice                              # noqa: E402
from build_exits import say_texts              # noqa: E402
import struct                                   # noqa: E402


def map_texts(d):
    with open(os.path.join(d, 'names.bin'), 'rb') as f:
        _, _, count = struct.unpack('<4sII', f.read(12))
        off = struct.unpack(f'<{count + 1}I', f.read(4 * (count + 1)))
        blob = f.read()
    t = {spoken_road(blob[off[i]:off[i + 1]].decode('utf-8')) for i in range(count)}
    t |= {p['n'] for p in json.load(open(os.path.join(d, 'places.json'), encoding='utf-8'))}
    t |= set(say_texts(d))
    t.discard('')
    return t


def main():
    args = sys.argv[1:]
    jobs = 8; prefix = ''
    if '--jobs' in args:
        i = args.index('--jobs'); jobs = int(args[i + 1]); del args[i:i + 2]
    if '--prefix' in args:
        i = args.index('--prefix'); prefix = args[i + 1]; del args[i:i + 2]
    master, d = args
    work = os.path.join(master, '_work', 'voice')
    clips_file = os.path.join(master, 'voice-clips.json')
    vc = json.load(open(clips_file, encoding='utf-8'))
    have = set(vc['texts'])
    new = sorted(map_texts(d) - have)
    print(f'{d}: {len(new):,} new texts to record', flush=True)
    if new:
        key = record(new, work, jobs)
        got = [t for t in new if os.path.exists(os.path.join(work, key[t] + '.aac'))]
        if len(got) < len(new):
            print(f'WARNING: {len(new) - len(got)} failed to record, e.g. {[t for t in new if t not in set(got)][:5]}')
        # Append to voice.bin (after checking it is exactly what voice-clips.json describes).
        vb = os.path.join(master, 'voice.bin')
        if os.path.getsize(vb) != vc['offsets'][-1]:
            sys.exit(f'voice.bin is {os.path.getsize(vb)} bytes but voice-clips.json says {vc["offsets"][-1]}')
        pos = vc['offsets'][-1]
        with open(vb, 'ab') as f:
            for t in got:
                data = open(os.path.join(work, key[t] + '.aac'), 'rb').read()
                f.write(data)
                vc['texts'].append(t); pos += len(data); vc['offsets'].append(pos)
        json.dump(vc, open(clips_file, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
        print(f'voice.bin now {pos / 1e6:.0f} MB, {len(vc["texts"]):,} clips', flush=True)
    # This map's index into the (longer) voice file.
    sys.argv = ['remap_voice.py', d, clips_file]
    remap_voice.main()
    if prefix:
        for n in ('voice.idx', 'voice.json'):
            os.replace(os.path.join(d, n), os.path.join(d, prefix + n))


if __name__ == '__main__':
    main()
