#!/usr/bin/env python3
"""Exit numbers and sign text per ramp → exits.bin + exits.json.

    python3 -I build/build_exits.py out/kentucky

Run after build_data.py (replays its way splitting, like build_lanes.py, and checks it lines up with
segments.bin). From OSM:
  exit number   ref on the highway=motorway_junction node where a ramp leaves the road
                (junction:ref on the ramp as a fallback)
  sign text     destination:ref ("I 64 West") and destination ("Louisville;Frankfort") on the ramp

exits.json: {"strings": ["", "115\\tI 64\\tLouisville;Frankfort", ...],      (exit, sign refs, sign places)
             "say": [["", ""], ["exit 115", "Louisville"], ...]}            (spoken forms; recorded clips)
exits.bin:  '<4sII' NAVJ, version, count; then u32 segment[count], u16 forward[count], u16 backward[count]
            (string ids; sorted by segment; only ramp pieces with an exit number or sign text).
"""
import array
import json
import os
import re
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_data import read_ways, CLASSES, haversine   # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'voice'))
from build_voice import spoken_road   # noqa: E402

LINKS = ('motorway_link', 'trunk_link', 'primary_link', 'secondary_link', 'tertiary_link')


def junction_refs(work):
    """OSM node id → exit number, from the junction nodes in the road extract."""
    opl = os.path.join(work, 'junctions.opl')
    subprocess.run(['osmium', 'tags-filter', '--overwrite', '-f', 'opl', '-o', opl,
                    os.path.join(work, 'roads.osm.pbf'), 'n/highway=motorway_junction'], check=True)
    refs = {}
    with open(opl, encoding='utf-8') as f:
        for line in f:
            if not line.startswith('n'):
                continue
            parts = line.split(' ')
            tags = {}
            for p in parts:
                if p.startswith('T'):
                    for kv in p[1:].split(','):
                        if '=' in kv:
                            k, v = kv.split('=', 1)
                            tags[unesc(k)] = unesc(v)
            ref = tags.get('ref') or tags.get('junction:ref')
            if ref and tags.get('noref') != 'yes':
                refs[int(parts[0][1:])] = ref.strip()
    return refs


def unesc(s):
    """OPL escapes: %xx% (hex code point)."""
    return re.sub(r'%([0-9a-fA-F]+)%', lambda m: chr(int(m.group(1), 16)), s)


def spoken_exit(ref):
    r = ref.split(';')[0].strip()
    r = re.sub(r'(\d)\s*([A-Za-z])$', lambda m: f'{m.group(1)} {m.group(2).upper()}', r)
    return f'exit {r}'


def spoken_sign(dref, dest):
    """What to say for "toward …": the first town on the sign, else the first road on it."""
    place = (dest.split(';')[0] if dest else '').strip()
    if place:
        return place
    ref = (dref.split(';')[0] if dref else '').strip()
    return spoken_road(ref) if ref else ''


def main():
    out = sys.argv[1]
    work = os.path.join(out, '_work')
    with open(os.path.join(out, 'segments.bin'), 'rb') as f:
        _, _, nseg, _ = struct.unpack('<4sIII', f.read(16))
        f.read(nseg + (4 - nseg % 4) % 4 + nseg * 16)
        shape_off = array.array('I'); shape_off.fromfile(f, nseg + 1)
    jref = junction_refs(work)
    # The backbone build drops unconnected pieces: map replayed pieces to the segments it kept.
    pmap = None
    pp = os.path.join(work, 'piece_seg.bin')
    if os.path.exists(pp):
        pmap = array.array('i'); pmap.frombytes(open(pp, 'rb').read())

    opl = os.path.join(work, 'roads.opl')
    def ok(tags, nodes):
        return (tags.get('highway') in CLASSES and len(nodes) >= 2 and tags.get('access') not in ('no', 'private')
                and tags.get('motor_vehicle') not in ('no', 'private') and tags.get('area') != 'yes')
    use = {}
    for _, tags, nodes in read_ways(opl):
        if ok(tags, nodes):
            for i, (nid, _, _) in enumerate(nodes):
                use[nid] = use.get(nid, 0) + (2 if i in (0, len(nodes) - 1) else 1)
    vertex_ids = {nid for nid, c in use.items() if c >= 2}
    del use

    strings = ['']; say = [['', '']]; index = {'': 0}
    def sid(ref, dref, dest):
        if not (ref or dref or dest):
            return 0
        v = f'{ref}\t{dref}\t{dest}'
        if v not in index:
            index[v] = len(strings); strings.append(v)
            say.append([spoken_exit(ref) if ref else '', spoken_sign(dref, dest)])
        return index[v]

    entries = []
    seg = 0; numbered = 0
    for _, tags, nodes in read_ways(opl):
        if not ok(tags, nodes):
            continue
        link = tags.get('highway') in LINKS
        ow = tags.get('oneway', '')
        oneway = 1 if ow in ('yes', 'true', '1') else -1 if ow == '-1' else 0
        if oneway == 0 and tags.get('highway') == 'motorway_link' and ow != 'no':
            oneway = 1
        dref = (tags.get('destination:ref') or '').strip()
        dest = (tags.get('destination') or tags.get('exit_to') or '').strip()
        own = (tags.get('junction:ref') or '').strip()
        start = 0
        for i in range(1, len(nodes)):
            if nodes[i][0] in vertex_ids or i == len(nodes) - 1:
                piece = nodes[start:i + 1]
                length = sum(haversine(piece[k][1], piece[k][2], piece[k + 1][1], piece[k + 1][2]) for k in range(len(piece) - 1))
                if piece[0][0] != piece[-1][0] or length > 1:
                    sg = pmap[seg] if pmap is not None else seg
                    if sg >= 0 and seg % 1009 == 0 and len(piece) != shape_off[sg + 1] - shape_off[sg]:
                        sys.exit(f'segment {seg} does not line up with segments.bin; rebuild with build_data.py first')
                    if link and sg >= 0:
                        # The exit number belongs to the piece that leaves the junction (in travel direction).
                        fref = jref.get(piece[0][0], own if start == 0 else '') if oneway >= 0 else ''
                        bref = jref.get(piece[-1][0], own if i == len(nodes) - 1 else '') if oneway <= 0 else ''
                        f = sid(fref, dref, dest) if oneway >= 0 else 0
                        b = sid(bref, dref, dest) if oneway <= 0 else 0
                        if fref or bref:
                            numbered += 1
                        if f or b:
                            entries.append((sg, f, b))
                    seg += 1
                start = i
    if seg != (len(pmap) if pmap is not None else nseg):
        sys.exit(f'replay gave {seg} pieces, segments.bin has {nseg}')
    if len(strings) > 65535:
        sys.exit('too many distinct exit strings for u16')
    with open(os.path.join(out, 'exits.bin'), 'wb') as f:
        f.write(struct.pack('<4sII', b'NAVJ', 1, len(entries)))
        array.array('I', [e[0] for e in entries]).tofile(f)
        array.array('H', [e[1] for e in entries]).tofile(f)
        array.array('H', [e[2] for e in entries]).tofile(f)
    json.dump({'version': 1, 'strings': strings, 'say': say}, open(os.path.join(out, 'exits.json'), 'w', encoding='utf-8'),
              separators=(',', ':'), ensure_ascii=False)
    print(f'{len(jref):,} numbered junctions; {len(entries):,} ramp pieces with sign data ({numbered:,} with an exit '
          f'number); {len(strings) - 1:,} distinct signs')


def say_texts(out):
    """Spoken texts the voice needs for exits (for build_voice.py / remap_voice.py)."""
    p = os.path.join(out, 'exits.json')
    if not os.path.exists(p):
        return []
    texts = set()
    for a, b in json.load(open(p, encoding='utf-8'))['say']:
        if a: texts.add(a)
        if b: texts.add(b)
    return sorted(texts)


if __name__ == '__main__':
    main()
