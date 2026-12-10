#!/usr/bin/env python3
"""Street + house-number search index for the Navigator.

    python3 -I build/build_addresses.py osm/kentucky-261207.osm.pbf out/kentucky [--tiger osm/tiger2026]

--tiger: folder of Census TIGER/Line ADDRFEAT county zips (tl_YYYY_21CCC_addrfeat.zip, public
domain, https://www2.census.gov/geo/tiger/). Their address ranges become points along each road
with estimated house numbers (flagged 0x40000000), so rural numbers can be found approximately.

Run after build_data.py (it reads segments.bin, names.bin and places.json from the output folder).

Streets come from the road data itself, so every named road can be searched even where no
addresses are mapped: road pieces with the same name that touch (or nearly touch) become one
street. House numbers come from OSM addr:housenumber + addr:street, attached to the nearest
street with that name (within 1 km); addresses on streets that aren't drivable roads in the data
get a street of their own.

Output:
  streets.bin    header '<4sIIIII' NAVA, version 2, names, streets, addresses, name-text bytes
                 u32 nameOff[names+1]       byte offsets into the name text (at the end)
                 u32 nameFirst[names+1]     streets of name i: nameFirst[i] .. nameFirst[i+1]
                 i32 lat[streets], i32 lon[streets]   a point on the street (microdegrees)
                 u16 place[streets] (+pad)  nearest town in places.json (0xFFFF none)
                 u32 addrOff[streets+1]     house numbers of street s: addrOff[s] .. addrOff[s+1]
                 utf-8 name text
                 search keys: normalise(name) per name, one per line ('\n'-terminated, ASCII),
                 so the phone searches one string with a regex instead of 100k small objects
  housenums.bin  header '<4sIII' NAVH, version, addresses; then per address (sorted by street,
                 then number): u32 number, i32 lat, i32 lon
"""
import array
import collections
import json
import math
import os
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # build_data, tiger
from build_data import parse_tags, unescape_opl, run   # noqa: E402

E6 = 1_000_000
MERGE_GAP_M = 300        # same-name road pieces closer than this are one street
MATCH_M = 1000           # an address joins a same-name street within this distance

# Must match normalise() in app/js/addresses.js.
ABBREV = {
    'rd': 'road', 'st': 'street', 'ave': 'avenue', 'av': 'avenue', 'dr': 'drive', 'ln': 'lane',
    'ct': 'court', 'cir': 'circle', 'blvd': 'boulevard', 'pkwy': 'parkway', 'pky': 'parkway',
    'pk': 'pike', 'pke': 'pike', 'hwy': 'highway', 'trl': 'trail', 'pl': 'place', 'ter': 'terrace',
    'sq': 'square', 'cv': 'cove', 'xing': 'crossing', 'mtn': 'mountain', 'hts': 'heights',
    'n': 'north', 's': 'south', 'e': 'east', 'w': 'west',
    'ne': 'northeast', 'nw': 'northwest', 'se': 'southeast', 'sw': 'southwest',
    'mt': 'mount', 'ft': 'fort', 'br': 'branch', 'crk': 'creek', 'cr': 'creek', 'spg': 'spring',
    'spgs': 'springs', 'hl': 'hill', 'hls': 'hills', 'vly': 'valley', 'rdg': 'ridge', 'ext': 'extension',
}


def normalise(s):
    s = s.lower().replace('&', ' and ')
    s = re.sub(r"[.'’,]", '', s)
    s = re.sub(r'[^a-z0-9]+', ' ', s).strip()
    s = ' '.join(ABBREV.get(t, t) for t in s.split())
    # Route numbers: "State Hwy 32" / "Kentucky 32" / "KY Route 32" → "ky 32"; "US Hwy 62" → "us 62".
    s = re.sub(r'\b(?:state|ky|kentucky)(?: highway| route| road)? (\d+[a-z]?)\b', r'ky \1', s)
    s = re.sub(r'\b(?:us|united states)(?: highway| route)? (\d+[a-z]?)\b', r'us \1', s)
    s = re.sub(r'\b(?:interstate|i)(?: highway)? (\d+)\b', r'i \1', s)
    return s


def pretty(s):
    """Census abbreviations spelled out for display: "N E County Line Rd" → "N E County Line Road"."""
    words = re.sub(r'[.]', '', s).split()
    out = []
    for i, w in enumerate(words):
        full = ABBREV.get(w.lower())
        # Single-letter directions stay as letters unless they lead or end the name.
        if full and (len(w) > 1 or i == 0 or i == len(words) - 1):
            out.append(full.title())
        else:
            out.append(w)
    return ' '.join(out)


def metres(lat1, lon1, lat2, lon2):
    k = math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lat2 - lat1) * 110540, (lon2 - lon1) * 111320 * k)


def bbox_gap(a, b):
    """Approximate gap in metres between two bboxes [minLat, minLon, maxLat, maxLon] (0 if overlapping)."""
    dlat = max(0, a[0] - b[2], b[0] - a[2])
    dlon = max(0, a[1] - b[3], b[1] - a[3])
    k = math.cos(math.radians(a[0]))
    return math.hypot(dlat * 110540, dlon * 111320 * k)


def point_gap(bb, lat, lon):
    return bbox_gap(bb, [lat, lon, lat, lon])


class UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, x):
        p = self.p
        while p[x] != x:
            p[x] = p[p[x]]
            x = p[x]
        return x

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def load_roads(out):
    with open(os.path.join(out, 'segments.bin'), 'rb') as f:
        _, _, nseg, npts = struct.unpack('<4sIII', f.read(16))
        f.read(nseg + (4 - nseg % 4) % 4)
        def take(code, n):
            a = array.array(code)
            a.fromfile(f, n)
            return a
        seg_name = take('I', nseg)
        take('f', nseg)
        seg_from = take('I', nseg)
        seg_to = take('I', nseg)
        shape_off = take('I', nseg + 1)
        shape = take('i', npts * 2)
    with open(os.path.join(out, 'names.bin'), 'rb') as f:
        _, _, count = struct.unpack('<4sII', f.read(12))
        off = array.array('I')
        off.fromfile(f, count + 1)
        blob = f.read()
    names = [blob[off[i]:off[i + 1]].decode('utf-8') for i in range(count)]
    return seg_name, seg_from, seg_to, shape_off, shape, names


def read_addresses(pbf, work):
    """Yield (number, street, city, lat, lon) for OSM objects with addr:housenumber + addr:street."""
    flt = os.path.join(work, 'addr.osm.pbf')
    opl = os.path.join(work, 'addr_loc.opl')
    run('osmium', 'tags-filter', '-O', '-o', flt, pbf, 'nw/addr:housenumber')
    run('osmium', 'add-locations-to-ways', '-O', '-f', 'opl', '-o', opl, flt)
    coord = re.compile(r'x(-?[\d.]+)y(-?[\d.]+)')
    with open(opl, encoding='utf-8') as f:
        for line in f:
            if 'addr:housenumber' not in line or line[0] not in 'nw':
                continue
            parts = line.rstrip('\n').split(' ')
            tags, lat, lon = {}, None, None
            for p in parts[1:]:
                if p.startswith('T'):
                    tags = parse_tags(p[1:])
                elif line[0] == 'n' and p.startswith('x') and len(p) > 1:
                    lon = float(p[1:])
                elif line[0] == 'n' and p.startswith('y') and len(p) > 1:
                    lat = float(p[1:])
                elif line[0] == 'w' and p.startswith('N'):
                    pts = [(float(y), float(x)) for x, y in coord.findall(p)]
                    if pts:      # centroid of the outline's points (closed rings repeat the first)
                        if len(pts) > 1 and pts[0] == pts[-1]:
                            pts = pts[:-1]
                        lat = sum(q[0] for q in pts) / len(pts)
                        lon = sum(q[1] for q in pts) / len(pts)
            num = re.match(r'\s*(\d+)', tags.get('addr:housenumber', ''))
            street = tags.get('addr:street', '').split(';')[0].strip()
            if lat is None or not num or not street:
                continue
            yield int(num.group(1)), street, tags.get('addr:city', ''), lat, lon


ESTIMATED = 0x40000000     # flag on house numbers that come from Census ranges, not real addresses
ANCHOR_M = 150             # along a range, a point at least this often


def add_tiger(tiger_dir, by_key, extra):
    """Census address ranges → points along each road edge with estimated numbers (flagged)."""
    import glob
    from tiger import read_county
    n_rng = matched = n_anchor = 0
    for path in sorted(glob.glob(os.path.join(tiger_dir, '*_addrfeat.zip'))):
        county = os.path.basename(path).split('_')[2]
        for row, line in read_county(path):
            if len(line) < 2 or not row['FULLNAME']:
                continue
            if not any(row[x + 'FROMHN'].isdigit() and row[x + 'TOHN'].isdigit() for x in 'LR'):
                continue
            key = normalise(row['FULLNAME'])
            pts = [(lat, lon) for lon, lat in line]
            cum = [0.0]
            for i in range(1, len(pts)):
                cum.append(cum[-1] + metres(pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1]))
            total = cum[-1] or 1.0
            mid = pts[len(pts) // 2]
            best, bd = None, MATCH_M
            for st in by_key.get(key, ()):
                d = point_gap(st['bbox'], mid[0], mid[1])
                if d < bd:
                    best, bd = st, d
            on_road = best is not None
            if best is None:
                ek = (key, 'census' + county)
                best = extra.get(ek)
                if best is None:
                    best = extra[ek] = {'name': pretty(row['FULLNAME']), 'key': key, 'bbox': [mid[0], mid[1], mid[0], mid[1]], 'addrs': [], 'lat': None, 'lon': None}
                b = best['bbox']
                best['bbox'] = [min(b[0], mid[0]), min(b[1], mid[1]), max(b[2], mid[0]), max(b[3], mid[1])]
            for side in ('L', 'R'):
                a, z = row[side + 'FROMHN'], row[side + 'TOHN']
                if not (a.isdigit() and z.isdigit()):
                    continue
                a, z = int(a), int(z)
                n_rng += 1
                matched += on_road
                step = 2 if (a - z) % 2 == 0 and row['PARITY' + side] in ('O', 'E') else 1
                last = -1e9
                for i, (lat, lon) in enumerate(pts):
                    if i not in (0, len(pts) - 1) and cum[i] - last < ANCHOR_M:
                        continue
                    last = cum[i]
                    f = cum[i] / total
                    num = a + (z - a) * f
                    num = a + round((num - a) / step) * step          # keep the side's odd/even
                    best['addrs'].append((num | ESTIMATED, round(lat * E6), round(lon * E6)))
                    n_anchor += 1
    return n_rng, matched, n_anchor


def main():
    args = sys.argv[1:]
    tiger_dir = None
    if '--tiger' in args:
        i = args.index('--tiger')
        tiger_dir = args[i + 1]
        del args[i:i + 2]
    if len(args) != 2:
        sys.exit(__doc__)
    pbf, out = args
    work = os.path.join(out, '_work')
    os.makedirs(work, exist_ok=True)
    t0 = time.time()

    print('1. streets from the road data')
    seg_name, seg_from, seg_to, shape_off, shape, names = load_roads(out)
    nseg = len(seg_name)
    uf = UF(nseg)
    at_vertex = {}
    for s in range(nseg):
        nm = seg_name[s]
        if not nm:
            continue
        for v in (seg_from[s], seg_to[s]):
            k = (v, nm)
            if k in at_vertex:
                uf.union(s, at_vertex[k])
            else:
                at_vertex[k] = s
    del at_vertex
    comp = {}       # root -> [nameId, bbox]
    for s in range(nseg):
        nm = seg_name[s]
        if not nm:
            continue
        r = uf.find(s)
        a, b = shape_off[s], shape_off[s + 1]
        lats = shape[2 * a:2 * b:2]
        lons = shape[2 * a + 1:2 * b:2]
        bb = [min(lats) / E6, min(lons) / E6, max(lats) / E6, max(lons) / E6]
        c = comp.get(r)
        if c is None:
            comp[r] = [nm, bb, [s]]
        else:
            cb = c[1]
            c[1] = [min(cb[0], bb[0]), min(cb[1], bb[1]), max(cb[2], bb[2]), max(cb[3], bb[3])]
            c[2].append(s)
    print(f'   {len(comp):,} connected same-name road pieces')

    # Merge same-name pieces that nearly touch (divided roads, gaps where a short bit is unnamed).
    # Road labels are "Name (ref)" when a road has both; the street is "Name". Pieces are grouped by
    # that, so "Nicholasville Road" and "Nicholasville Road (US 27)" make one street.
    plain = [re.sub(r'\s*\(.*\)$', '', n).split(';')[0].strip() for n in names]
    by_name = collections.defaultdict(list)
    for c in comp.values():
        by_name[plain[c[0]]].append(c)
    streets = []     # dicts: name (display), key, bbox, segs, addrs
    for nm, cs in by_name.items():
        merged = []
        for c in sorted(cs, key=lambda c: c[1][0]):
            for m in merged:
                if bbox_gap(m['bbox'], c[1]) < MERGE_GAP_M:
                    b = m['bbox']
                    m['bbox'] = [min(b[0], c[1][0]), min(b[1], c[1][1]), max(b[2], c[1][2]), max(b[3], c[1][3])]
                    m['segs'] += c[2]
                    break
            else:
                merged.append({'name': nm, 'key': normalise(nm), 'bbox': c[1], 'segs': list(c[2]), 'addrs': []})
        streets.extend(merged)
    print(f'   {len(streets):,} streets ({len(by_name):,} names)')

    # A point on each street: its shape point nearest the bbox centre.
    for st in streets:
        b = st['bbox']
        clat, clon = (b[0] + b[2]) / 2 * E6, (b[1] + b[3]) / 2 * E6
        best, bp = None, None
        for s in st['segs']:
            for i in range(shape_off[s], shape_off[s + 1]):
                d = (shape[2 * i] - clat) ** 2 + (shape[2 * i + 1] - clon) ** 2
                if best is None or d < best:
                    best, bp = d, (shape[2 * i], shape[2 * i + 1])
        st['lat'], st['lon'] = bp
        del st['segs']

    print('2. house numbers')
    by_key = collections.defaultdict(list)
    for st in streets:
        by_key[st['key']].append(st)
    extra = {}           # (key, city) -> street made from addresses alone
    n_addr = matched = 0
    seen = set()
    for num, street, city, lat, lon in read_addresses(pbf, work):
        key = normalise(street)
        if (key, num, round(lat, 4), round(lon, 4)) in seen:      # apartments: one entry per building number
            continue
        seen.add((key, num, round(lat, 4), round(lon, 4)))
        n_addr += 1
        best, bd = None, MATCH_M
        for st in by_key.get(key, ()):
            d = point_gap(st['bbox'], lat, lon)
            if d < bd:
                best, bd = st, d
        if best is None:
            ek = (key, city.lower())
            best = extra.get(ek)
            if best is None:
                best = extra[ek] = {'name': street, 'key': key, 'bbox': [lat, lon, lat, lon], 'addrs': [], 'lat': None, 'lon': None}
            b = best['bbox']
            best['bbox'] = [min(b[0], lat), min(b[1], lon), max(b[2], lat), max(b[3], lon)]
        else:
            matched += 1
        best['addrs'].append((num, round(lat * E6), round(lon * E6)))
    if tiger_dir:
        n_rng, t_matched, n_anchor = add_tiger(tiger_dir, by_key, extra)
        print(f'   Census ranges: {n_rng:,} ({t_matched:,} on mapped roads) → {n_anchor:,} estimated-number points')
    for st in extra.values():
        a = st['addrs'][len(st['addrs']) // 2]
        st['lat'], st['lon'] = a[1], a[2]
    streets.extend(extra.values())
    print(f'   {n_addr:,} addresses: {matched:,} on mapped roads, {n_addr - matched:,} on {len(extra):,} address-only streets')

    print('3. nearest town for each street')
    places = json.load(open(os.path.join(out, 'places.json'), encoding='utf-8'))
    grid = collections.defaultdict(list)
    for i, p in enumerate(places):
        grid[(int(p['lat'] * 5), int(p['lon'] * 5))].append(i)
    for st in streets:
        lat, lon = st['lat'] / E6, st['lon'] / E6
        gy, gx = int(lat * 5), int(lon * 5)
        best, bd = 0xFFFF, 30000
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for i in grid.get((gy + dy, gx + dx), ()):
                    d = metres(lat, lon, places[i]['lat'], places[i]['lon'])
                    if d < bd:
                        best, bd = i, d
        st['place'] = best

    print('4. writing streets.bin, housenums.bin')
    streets.sort(key=lambda s: (s['name'].lower(), s['name']))
    uniq = []
    name_first = array.array('I')
    for i, st in enumerate(streets):
        if not uniq or uniq[-1] != st['name']:
            uniq.append(st['name'])
            name_first.append(i)
    name_first.append(len(streets))
    blob = bytearray()
    name_off = array.array('I', [0])
    for n in uniq:
        blob += n.encode('utf-8')
        name_off.append(len(blob))
    lat = array.array('i', (s['lat'] for s in streets))
    lon = array.array('i', (s['lon'] for s in streets))
    place = array.array('H', (s['place'] for s in streets))
    addr_off = array.array('I', [0])
    recs = array.array('i')
    for st in streets:
        for num, la, lo in sorted(st['addrs'], key=lambda r: (r[0] & ~ESTIMATED, r[0])):
            if not 0 <= (num & ~ESTIMATED) <= 10_000_000:
                continue                     # junk in the data ("1234567890"): no real house number is this big
            recs.extend((num, la, lo))
        addr_off.append(len(recs) // 3)
    with open(os.path.join(out, 'streets.bin'), 'wb') as f:
        f.write(struct.pack('<4sIIIII', b'NAVA', 2, len(uniq), len(streets), len(recs) // 3, len(blob)))
        name_off.tofile(f)
        name_first.tofile(f)
        lat.tofile(f)
        lon.tofile(f)
        place.tofile(f)
        if len(place) % 2:
            f.write(b'\0\0')
        addr_off.tofile(f)
        f.write(blob)
        f.write(''.join(normalise(n) + '\n' for n in uniq).encode('ascii'))
    with open(os.path.join(out, 'housenums.bin'), 'wb') as f:
        f.write(struct.pack('<4sIII', b'NAVH', 1, len(recs) // 3, 0))
        recs.tofile(f)
    meta_path = os.path.join(out, 'meta.json')
    meta = json.load(open(meta_path))
    meta['streets'] = len(streets)
    meta['street_names'] = len(uniq)
    meta['addresses'] = len(recs) // 3
    json.dump(meta, open(meta_path, 'w'), indent=1)
    for n in ('streets.bin', 'housenums.bin'):
        print(f'   {n}: {os.path.getsize(os.path.join(out, n)) / 1e6:.1f} MB')
    print(f'done in {time.time() - t0:.0f} s')


if __name__ == '__main__':
    main()
