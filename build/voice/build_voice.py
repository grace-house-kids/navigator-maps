#!/usr/bin/env python3
"""Voice pack for spoken directions: every road name and town plus the fixed phrases, recorded with
the Mac's Samantha voice (speak.swift) and packed into one file the phone slices clips out of.

    python3 -I build/voice/build_voice.py out/kentucky [--jobs 8]

Writes out/kentucky/voice.bin (ADTS AAC clips back to back), voice.idx (binary: clip offsets,
clip per names.bin id, clip per places.json entry; -1 = none) and voice.json ({phrases: {text: clip}}).
Phrases are recorded whole ("in half a mile, turn left onto") so a prompt is at most
phrase + name, which sounds far more natural than word-by-word stitching. Re-running reuses clips
already recorded (cache in out/kentucky/_work/voice/).
"""
import json
import os
import re
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

# Must match js/voice.js.
VERBS = ['turn left', 'turn right', 'bear left', 'bear right', 'turn sharp left', 'turn sharp right',
         'make a U-turn', 'keep left', 'keep right', 'continue', 'take the exit on the right',
         'take the exit on the left', 'take the ramp', 'merge']
CONNS = ['', 'onto', 'to stay on', 'toward', 'to']
FEET = [200, 300, 400, 500, 600, 800, 1000]
MILES = [0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 20, 25, 30, 40, 50, 60, 70, 80, 90, 100]


def dist_words(x, feet):
    if feet:
        return f'{x} feet'
    return {0.25: 'a quarter mile', 0.5: 'half a mile', 0.75: 'three quarters of a mile', 1: '1 mile',
            1.5: '1 and a half miles'}.get(x, f'{x:g} miles')


def phrases():
    out = []
    dists = [dist_words(f, True) for f in FEET] + [dist_words(m, False) for m in MILES if m <= 10]
    for v in VERBS:
        for c in CONNS:
            vc = f'{v} {c}'.strip()
            out.append(vc)
            out.append(f'then {vc}')
            for d in dists:
                out.append(f'in {d}, {vc}')
    for m in MILES:
        out.append(f'continue for {dist_words(m, False)}')
    for d in dists:
        for side in ('left', 'right'):
            out.append(f'in {d}, your destination is on the {side}')
        out.append(f'in {d}, you will arrive at')
    out += ['you have arrived', 'you have arrived at', 'your destination is on the left',
            'your destination is on the right', 'your destination', 'home', 'work',
            'rerouting', 'starting route to', 'starting route']
    # Numbered exits are said in pieces: "in 1 mile, take" + "exit 115" + "on the right toward" + "Louisville".
    out += ['take', 'then take'] + [f'in {d}, take' for d in dists]
    out += ['on the left', 'on the right', 'on the left toward', 'on the right toward']
    out += ['use the left lane', 'use the left 2 lanes', 'use the left 3 lanes', 'use the right lane',
            'use the right 2 lanes', 'use the right 3 lanes', 'use the middle lane', 'use the 2 middle lanes']
    return out


def spoken_road(label):
    """How to say a road label: "Nicholasville Road (US 27)" → "Nicholasville Road"; "KY 4" → "Kentucky 4"."""
    m = re.match(r'^(.*?)\s*\(([^)]*)\)$', label)
    base, ref = (m.group(1), m.group(2)) if m else (label, '')
    base = base.split(';')[0].strip()
    if base and not re.match(r'^(KY|US|I|SR|CR)[ -]?\d', base, re.I):
        return base
    r = (base or ref).split(';')[0].strip()
    r = re.sub(r'^KY[ -]?', 'Kentucky ', r)
    r = re.sub(r'^US[ -]?', 'U.S. ', r)
    r = re.sub(r'^I[ -]?(\d)', r'Interstate \1', r)
    r = re.sub(r'^CR[ -]?', 'County Road ', r, flags=re.I)
    r = re.sub(r'(\d)([A-Z])$', r'\1 \2', r)          # "31E" → "31 E"
    return r


def clip_key(text):
    import hashlib
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def record(texts, work, jobs=8):
    """Record every text not in the cache yet (work/<sha1>.aac) with speak.swift, `jobs` at a time.
    Returns text → cache key."""
    key = {t: clip_key(t) for t in texts}
    todo = [t for t in texts if not os.path.exists(os.path.join(work, key[t] + '.aac'))]
    print(f'{len(todo):,} not recorded yet', flush=True)
    if todo:
        speak = os.path.join(work, 'speak')
        if not os.path.exists(speak):
            subprocess.run(['swiftc', '-O', '-o', speak, os.path.join(HERE, 'speak.swift')], check=True,
                           stderr=subprocess.DEVNULL)
        lists = []
        for j in range(jobs):
            p = os.path.join(work, f'list{j}.tsv')
            with open(p, 'w', encoding='utf-8') as f:
                for t in todo[j::jobs]:
                    f.write(f'{key[t]}\t{t}\n')
            lists.append(p)
        procs = [subprocess.Popen([speak, p, work]) for p in lists]
        for p in procs:
            p.wait()
    return key


def main():
    args = sys.argv[1:]
    jobs = 8
    if '--jobs' in args:
        i = args.index('--jobs'); jobs = int(args[i + 1]); del args[i:i + 2]
    out = args[0]
    work = os.path.join(out, '_work', 'voice')
    os.makedirs(work, exist_ok=True)
    t0 = time.time()

    with open(os.path.join(out, 'names.bin'), 'rb') as f:
        _, _, count = struct.unpack('<4sII', f.read(12))
        off = struct.unpack(f'<{count + 1}I', f.read(4 * (count + 1)))
        blob = f.read()
    labels = [blob[off[i]:off[i + 1]].decode('utf-8') for i in range(count)]
    places = json.load(open(os.path.join(out, 'places.json'), encoding='utf-8'))

    texts = {}                    # spoken text → clip number
    # Keep the clip order of the previous build (voice-clips.json) and only append new texts, so the
    # voice.bin already on the phone stays a valid prefix and its index can be rebuilt without audio.
    order_file = os.path.join(out, 'voice-clips.json')
    if os.path.exists(order_file):
        for t in json.load(open(order_file, encoding='utf-8'))['texts']:
            texts[t] = len(texts)
    def clip(text):
        text = text.strip()
        if not text:
            return -1
        if text not in texts:
            texts[text] = len(texts)
        return texts[text]
    phrase_clip = {p: clip(p) for p in phrases()}
    # Exit numbers and sign text ("exit 115", "Louisville") from exits.json, looked up as phrases.
    sys.path.insert(0, os.path.dirname(HERE))
    from build_exits import say_texts
    for t in say_texts(out):
        phrase_clip[t] = clip(t)
    name_clip = [clip(spoken_road(l)) if l else -1 for l in labels]
    place_clip = [clip(p['n']) for p in places]
    print(f'{len(texts):,} clips to record ({len(phrase_clip):,} phrases, {count:,} road labels, {len(places):,} places)')

    key = record(texts, work, jobs)
    missing = [t for t in texts if not os.path.exists(os.path.join(work, key[t] + '.aac'))]
    if missing:
        print(f'WARNING: {len(missing)} clips failed, e.g. {missing[:5]}')

    # Pack.
    order = sorted(texts, key=texts.get)
    clips = []
    with open(os.path.join(out, 'voice.bin'), 'wb') as f:
        pos = 0
        for t in order:
            p = os.path.join(work, key[t] + '.aac')
            data = open(p, 'rb').read() if os.path.exists(p) else b''
            f.write(data)
            clips.append([pos, len(data)])
            pos += len(data)
    # Big tables as binary (one typed array each on the phone, not 100k small JS objects):
    # voice.idx = '<4sIIII' NAVV, version, clips, names, places; u32 clipOff[clips+1];
    # i32 nameClip[names]; i32 placeClip[places]. Phrases (a few thousand) in voice.json.
    import array
    with open(os.path.join(out, 'voice.idx'), 'wb') as f:
        f.write(struct.pack('<4sIIII', b'NAVV', 1, len(clips), count, len(places)))
        array.array('I', [c[0] for c in clips] + [pos]).tofile(f)
        array.array('i', name_clip).tofile(f)
        array.array('i', place_clip).tofile(f)
    json.dump({'version': 1, 'voice': 'Samantha', 'phrases': phrase_clip},
              open(os.path.join(out, 'voice.json'), 'w'), separators=(',', ':'))
    # Text of every clip, in voice.bin order, with byte offsets: lets build/voice/remap_voice.py relink
    # a newly built map's road names to these recordings without the audio (the monthly cloud build).
    json.dump({'version': 1, 'texts': order, 'offsets': [c[0] for c in clips] + [pos]},
              open(order_file, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
    print(f'voice.bin {pos / 1e6:.0f} MB, voice.json {os.path.getsize(os.path.join(out, "voice.json")) / 1e6:.1f} MB, {time.time() - t0:.0f} s')


if __name__ == '__main__':
    main()
