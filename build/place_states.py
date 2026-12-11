#!/usr/bin/env python3
"""The US state of each city/town, from the Census state boundaries (build/data/cb_2025_us_state_500k.zip,
1:500,000 cartographic boundary file, ~100 m accurate). build_data.py calls add_states(places) so every
place in places.json gets 's': "KY" (search reads "Boston, MA" and shows the state next to the name).

    python3 -I build/place_states.py places.json [bb-places.json ...]    # add 's' to existing files in place
"""
import array
import io
import json
import math
import os
import struct
import sys
import zipfile

ZIP = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'cb_2025_us_state_500k.zip')
BAND = 0.02          # degrees of latitude per edge bucket


def _read(z, ext):
    name = next(n for n in z.namelist() if n.endswith(ext))
    return z.read(name)


def _dbf_codes(b):
    n, hlen, rlen = struct.unpack_from('<IHH', b, 4)
    fields, off, pos = [], 1, 32
    while b[pos] != 0x0D:
        name = b[pos:pos + 11].split(b'\0')[0].decode()
        flen = b[pos + 16]
        fields.append((name, off, flen)); off += flen; pos += 32
    _, foff, flen = next(f for f in fields if f[0] == 'STUSPS')
    return [b[hlen + i * rlen + foff: hlen + i * rlen + foff + flen].decode().strip() for i in range(n)]


def _shp_rings(b):
    out, pos = [], 100
    while pos < len(b):
        _, clen = struct.unpack_from('>ii', b, pos); pos += 8
        stype, = struct.unpack_from('<i', b, pos)
        rings = []
        if stype == 5:
            nparts, npts = struct.unpack_from('<ii', b, pos + 36)
            parts = list(struct.unpack_from(f'<{nparts}i', b, pos + 44)) + [npts]
            pts = struct.unpack_from(f'<{2 * npts}d', b, pos + 44 + 4 * nparts)
            for k in range(nparts):
                rings.append(array.array('d', pts[2 * parts[k]: 2 * parts[k + 1]]))   # x, y, x, y…
        out.append(rings)
        pos += 2 * clen
    return out


class States:
    def __init__(self, path=ZIP):
        with zipfile.ZipFile(path) as z:
            codes = _dbf_codes(_read(z, '.dbf'))
            shapes = _shp_rings(_read(z, '.shp'))
        self.states = []
        for code, rings in zip(codes, shapes):
            xs = [r[i] for r in rings for i in range(0, len(r), 2)]
            ys = [r[i] for r in rings for i in range(1, len(r), 2)]
            bands = {}
            for r in rings:
                for i in range(0, len(r) - 2, 2):
                    x1, y1, x2, y2 = r[i], r[i + 1], r[i + 2], r[i + 3]
                    if y1 == y2:
                        continue
                    for band in range(math.floor(min(y1, y2) / BAND), math.floor(max(y1, y2) / BAND) + 1):
                        bands.setdefault(band, []).append((x1, y1, x2, y2))
            self.states.append((code, (min(xs), min(ys), max(xs), max(ys)), rings, bands))

    def _inside(self, st, lat, lon):
        inside = False
        for x1, y1, x2, y2 in st[3].get(math.floor(lat / BAND), ()):
            if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                inside = not inside
        return inside

    def state_of(self, lat, lon):
        near = [st for st in self.states if st[1][0] - 0.5 <= lon <= st[1][2] + 0.5 and st[1][1] - 0.5 <= lat <= st[1][3] + 0.5]
        for st in near:
            b = st[1]
            if b[0] <= lon <= b[2] and b[1] <= lat <= b[3] and self._inside(st, lat, lon):
                return st[0]
        # Just offshore or on a generalised coastline: the state with the nearest boundary point (within ~30 km).
        best, bestd = '', 0.3 ** 2
        k = math.cos(math.radians(lat)) ** 2
        for st in near:
            for r in st[2]:
                for i in range(0, len(r), 2):
                    d = (r[i + 1] - lat) ** 2 + (r[i] - lon) ** 2 * k
                    if d < bestd:
                        best, bestd = st[0], d
        return best


_states = None


def add_states(places):
    """Set p['s'] (two-letter state, '' outside the US) on every place dict."""
    global _states
    if _states is None:
        _states = States()
    for p in places:
        p['s'] = _states.state_of(p['lat'], p['lon'])
    return places


def main():
    for path in sys.argv[1:]:
        places = json.load(open(path, encoding='utf-8'))
        add_states(places)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(places, f, separators=(',', ':'), ensure_ascii=False)
        os.replace(path + '.tmp', path)
        missing = sum(1 for p in places if not p['s'])
        print(f'{path}: {len(places):,} places, {missing} without a state')


if __name__ == '__main__':
    main()
