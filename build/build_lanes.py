#!/usr/bin/env python3
"""Lane layout (OSM turn:lanes) per road piece → lanes.bin + lanes.json.

    python3 -I build/build_lanes.py out/kentucky

Run after build_data.py (replays its way splitting via build_speeds.osm_limits' logic and checks it
lines up with segments.bin).

turn:lanes          one-way roads: lanes in the direction of travel, left to right
turn:lanes:forward  two-way roads: lanes in the way's direction
turn:lanes:backward two-way roads: lanes against it
Values like "left|through|through;right" ("" or "none" = no marking).

lanes.json: {"strings": ["", "left|through", ...]}   (index 0 = none)
lanes.bin:  '<4sII' NAVK, version, count; then per entry u32 segment, u16 forward string, u16 backward
            string (sorted by segment; only segments that have lane data).
"""
import array
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_data import read_ways, CLASSES, haversine   # noqa: E402


def main():
    out = sys.argv[1]
    with open(os.path.join(out, 'segments.bin'), 'rb') as f:
        _, _, nseg, _ = struct.unpack('<4sIII', f.read(16))
        f.read(nseg + (4 - nseg % 4) % 4 + nseg * 16)
        shape_off = array.array('I'); shape_off.fromfile(f, nseg + 1)

    opl = os.path.join(out, '_work', 'roads.opl')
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

    strings = ['']; index = {'': 0}
    def sid(v):
        v = (v or '').strip()
        if not v or all(x in ('', 'none') for x in v.split('|')):
            return 0                      # no markings at all: nothing to say
        if v not in index:
            index[v] = len(strings); strings.append(v)
        return index[v]
    entries = []
    seg = 0
    for _, tags, nodes in read_ways(opl):
        if not ok(tags, nodes):
            continue
        ow = tags.get('oneway', '')
        oneway = ow in ('yes', 'true', '1') or (tags.get('highway') == 'motorway' and ow != 'no') or \
            tags.get('junction') in ('roundabout', 'circular')
        if oneway:
            fwd, back = sid(tags.get('turn:lanes') or tags.get('turn:lanes:forward')), 0
        elif ow == '-1':
            fwd, back = 0, sid(tags.get('turn:lanes') or tags.get('turn:lanes:backward'))
        else:
            fwd, back = sid(tags.get('turn:lanes:forward')), sid(tags.get('turn:lanes:backward'))
        start = 0
        for i in range(1, len(nodes)):
            if nodes[i][0] in vertex_ids or i == len(nodes) - 1:
                piece = nodes[start:i + 1]
                length = sum(haversine(piece[k][1], piece[k][2], piece[k + 1][1], piece[k + 1][2]) for k in range(len(piece) - 1))
                if piece[0][0] != piece[-1][0] or length > 1:
                    if seg % 1009 == 0 and len(piece) != shape_off[seg + 1] - shape_off[seg]:
                        sys.exit(f'segment {seg} does not line up with segments.bin; rebuild with build_data.py first')
                    if fwd or back:
                        entries.append((seg, fwd, back))
                    seg += 1
                start = i
    if seg != nseg:
        sys.exit(f'replay gave {seg} pieces, segments.bin has {nseg}')
    if len(strings) > 65535:
        sys.exit('too many distinct lane strings for u16')
    with open(os.path.join(out, 'lanes.bin'), 'wb') as f:
        f.write(struct.pack('<4sII', b'NAVK', 1, len(entries)))
        array.array('I', [e[0] for e in entries]).tofile(f)
        array.array('H', [e[1] for e in entries]).tofile(f)
        array.array('H', [e[2] for e in entries]).tofile(f)
    json.dump({'version': 1, 'strings': strings}, open(os.path.join(out, 'lanes.json'), 'w'), separators=(',', ':'))
    print(f'{len(entries):,} road pieces with lane data, {len(strings) - 1:,} distinct layouts; '
          f'lanes.bin {os.path.getsize(os.path.join(out, "lanes.bin")) / 1e3:.0f} KB')


if __name__ == '__main__':
    main()
