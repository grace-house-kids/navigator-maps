#!/usr/bin/env python3
"""Speed limit (mph) for every road piece in segments.bin → speeds.bin.

    python3 -I build/build_speeds.py out/kentucky [--kytc osm/kytc-speed]

Run after build_data.py (same OSM extract; it replays the same way-splitting to line up with
segments.bin and checks that it does). Also for the national backbone (build_backbone.sh), where
_work/piece_seg.bin says which road pieces build_data.py --major kept.

Sources, in order of preference:
  1. KYTC "State Road Speed Limits" (Kentucky Transportation Cabinet, CC0): official limits for all
     state-maintained roads, fetched as ArcGIS JSON pages (part_*.json, outSR=4326) into --kytc.
     Matched to road pieces by geometry: sample points along the piece, nearest KYTC line within
     20 m running the same way (±30°), majority vote.
  2. OSM maxspeed / maxspeed:forward on the way (city streets, where mapped).
  0 = unknown (the phone shows no sign).

speeds.bin: '<4sII' NAVL, version, segments; then u8 mph per segment.
"""
import array
import glob
import json
import math
import os
import struct
import sys
import time
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_data import read_ways, CLASSES, haversine, drivable, replay_split, keep_piece   # noqa: E402

CELL = 0.005          # degrees, KYTC spatial index
MATCH_M = 20
ANGLE = 30


def osm_mph(tag):
    if not tag:
        return 0
    t = tag.strip().lower().split(';')[0]
    try:
        if t.endswith('mph'):
            v = float(t[:-3])
        else:
            v = float(t.split()[0]) / 1.609344
    except ValueError:
        return 0
    v = int(round(v / 5) * 5)
    return v if 5 <= v <= 85 else 0


def osm_limits(opl):
    """Replay build_data.py's way splitting; returns (mph per segment, shape point count per segment)."""
    vertex_ids, blocked = replay_split(opl)
    mph = array.array('B'); npts = array.array('I')
    for _, tags, nodes in read_ways(opl):
        if not drivable(tags, nodes):
            continue
        limit = osm_mph(tags.get('maxspeed') or tags.get('maxspeed:forward'))
        start = 0
        for i in range(1, len(nodes)):
            if nodes[i][0] in vertex_ids or i == len(nodes) - 1:
                piece = nodes[start:i + 1]
                length = sum(haversine(piece[k][1], piece[k][2], piece[k + 1][1], piece[k + 1][2]) for k in range(len(piece) - 1))
                if keep_piece(piece, length, blocked):
                    mph.append(limit)
                    npts.append(len(piece))
                start = i
    return mph, npts


def load_kytc(folder):
    """KYTC lines → list of (mph, [(lat, lon), ...])."""
    lines = []
    for f in sorted(glob.glob(os.path.join(folder, 'part_*.json'))):
        for feat in json.load(open(f)).get('features', []):
            lim = feat['attributes'].get('SPEEDLIM')
            if not lim:
                continue
            for path in (feat.get('geometry') or {}).get('paths', []):
                lines.append((int(lim), [(y, x) for x, y in path]))
    return lines


def main():
    args = sys.argv[1:]
    kytc = None
    if '--kytc' in args:
        i = args.index('--kytc'); kytc = args[i + 1]; del args[i:i + 2]
    out = args[0]
    t0 = time.time()

    with open(os.path.join(out, 'segments.bin'), 'rb') as f:
        _, _, nseg, npts_total = struct.unpack('<4sIII', f.read(16))
        f.read(nseg + (4 - nseg % 4) % 4)
        def take(code, n):
            a = array.array(code); a.fromfile(f, n); return a
        take('I', nseg); seglen = take('f', nseg); take('I', nseg); take('I', nseg)
        shape_off = take('I', nseg + 1)
        shape = take('i', npts_total * 2)

    print('1. OSM maxspeed per road piece')
    osm, npts = osm_limits(os.path.join(out, '_work', 'roads.opl'))
    # The backbone build (build_data.py --major) drops pieces that aren't joined to the rest: map the
    # replayed pieces to the segments it kept.
    pp = os.path.join(out, '_work', 'piece_seg.bin')
    if os.path.exists(pp):
        pmap = array.array('i'); pmap.frombytes(open(pp, 'rb').read())
        if len(pmap) != len(osm):
            sys.exit(f'segment mismatch: replay gave {len(osm)} pieces, piece_seg.bin has {len(pmap)}. Rebuild with build_data.py first.')
        kept, kept_npts = array.array('B', bytes(nseg)), array.array('I', bytes(4 * nseg))
        for p, s in enumerate(pmap):
            if s >= 0:
                kept[s] = osm[p]; kept_npts[s] = npts[p]
        osm, npts = kept, kept_npts
    if len(osm) != nseg or any(npts[s] != shape_off[s + 1] - shape_off[s] for s in range(0, nseg, 997)):
        sys.exit(f'segment mismatch: replay gave {len(osm)} pieces, segments.bin has {nseg}. Rebuild with build_data.py first.')
    print(f'   {sum(1 for v in osm if v):,} pieces with an OSM limit')

    limits = array.array('B', osm)
    if kytc:
        print('2. KYTC state road limits')
        lines = load_kytc(kytc)
        grid = defaultdict(list)       # cell → [(line, i)] pieces of KYTC lines
        for li, (_, pts) in enumerate(lines):
            for i in range(len(pts) - 1):
                (a1, o1), (a2, o2) = pts[i], pts[i + 1]
                for cy in range(int(min(a1, a2) / CELL), int(max(a1, a2) / CELL) + 1):
                    for cx in range(int(math.floor(min(o1, o2) / CELL)), int(math.floor(max(o1, o2) / CELL)) + 1):
                        grid[(cy, cx)].append((li, i))
        print(f'   {len(lines):,} lines, {len(grid):,} index cells')
        k = math.cos(math.radians(37.8))
        def near(lat, lon, brg):
            best, bd = 0, MATCH_M
            cy, cx = int(lat / CELL), int(math.floor(lon / CELL))
            seen = set()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for li, i in grid.get((cy + dy, cx + dx), ()):
                        if (li, i) in seen:
                            continue
                        seen.add((li, i))
                        (a1, o1), (a2, o2) = lines[li][1][i], lines[li][1][i + 1]
                        vx, vy = (o2 - o1) * 111320 * k, (a2 - a1) * 110540
                        px, py = (lon - o1) * 111320 * k, (lat - a1) * 110540
                        l2 = vx * vx + vy * vy
                        t = max(0.0, min(1.0, (px * vx + py * vy) / l2)) if l2 else 0.0
                        d = math.hypot(px - t * vx, py - t * vy)
                        if d >= bd or not l2:
                            continue
                        lb = math.degrees(math.atan2(vx, vy)) % 180
                        diff = abs(lb - brg) % 180
                        if min(diff, 180 - diff) > ANGLE:
                            continue
                        best, bd = lines[li][0], d
            return best
        matched = changed = mixed = 0; mixed_m = 0.0
        for s in range(nseg):
            a, b = shape_off[s], shape_off[s + 1]
            lat0, lon0 = shape[2 * a] / 1e6, shape[2 * a + 1] / 1e6
            if (int(lat0 / CELL), int(math.floor(lon0 / CELL))) not in grid and \
               (int(shape[2 * b - 2] / 1e6 / CELL), int(math.floor(shape[2 * b - 1] / 1e6 / CELL))) not in grid:
                continue
            votes = Counter()
            n = b - a
            picks = sorted(set([a + (n - 1) * j // 4 for j in range(5)]))
            for p in picks:
                q = min(p + 1, b - 1); r = max(p - 1, a) if q == p else p
                la1, lo1 = shape[2 * r] / 1e6, shape[2 * r + 1] / 1e6
                la2, lo2 = shape[2 * q] / 1e6, shape[2 * q + 1] / 1e6
                brg = math.degrees(math.atan2((lo2 - lo1) * k, la2 - la1)) % 180
                v = near((la1 + la2) / 2, (lo1 + lo2) / 2, brg)
                if v:
                    votes[v] += 1
            if votes:
                v, c = votes.most_common(1)[0]
                if c * 2 >= len(picks):          # most of the piece lies along that KYTC line
                    matched += 1
                    if len(votes) > 1:             # the state limit changes along the piece
                        mixed += 1; mixed_m += seglen[s]
                    if limits[s] and limits[s] != v:
                        changed += 1
                    limits[s] = v
        print(f'   {matched:,} road pieces matched to state limits ({changed:,} differed from OSM; state wins)')
        print(f'   {mixed:,} of them ({mixed_m / 1609.344:,.0f} mi) touch more than one state limit: the most common one is used')

    with open(os.path.join(out, 'speeds.bin'), 'wb') as f:
        f.write(struct.pack('<4sII', b'NAVL', 1, nseg))
        limits.tofile(f)
    known = sum(1 for v in limits if v)
    print(f'speeds.bin: {known:,} of {nseg:,} pieces have a limit; {time.time() - t0:.0f} s')


if __name__ == '__main__':
    main()
