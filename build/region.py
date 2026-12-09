#!/usr/bin/env python3
"""The map area: Kentucky plus a band around it, as an osmium .poly file.

    python3 -I build/region.py kentucky.poly 100 region.poly

Kentucky's outline (Geofabrik's kentucky.poly) is rasterised on a 0.05° grid; every cell inside it
or within <km> of its border is kept; each grid row's runs of kept cells become one rectangle ring
in the output (osmium extract treats the rings together as one area). Whole neighbouring states
would be ~12x Kentucky's road network — far more than the phone's memory holds — so the map stops
about 100 km (60 mi) past the border: Cincinnati, Dayton, Evansville, Nashville, Clarksville,
Huntington, Charleston WV and the Tri-Cities are inside.
"""
import math
import sys

CELL = 0.05


def read_poly(path):
    """osmium/Geofabrik .poly: name line, then sections (name, "lon lat" lines, END), then END.
    Sections whose name starts with "!" are holes (ignored: Kentucky has none that matter)."""
    lines = [l.strip() for l in open(path) if l.strip()]
    rings, i = [], 1
    while i < len(lines) and lines[i] != 'END':
        hole = lines[i].startswith('!')
        i += 1
        ring = []
        while lines[i] != 'END':
            lon, lat = lines[i].split()[:2]
            ring.append((float(lat), float(lon)))
            i += 1
        i += 1
        if not hole and len(ring) > 2:
            rings.append(ring)
    return rings


def inside(lat, lon, rings):
    c = False
    for ring in rings:
        n = len(ring)
        for i in range(n):
            (a1, o1), (a2, o2) = ring[i], ring[(i + 1) % n]
            if (a1 > lat) != (a2 > lat) and lon < o1 + (lat - a1) * (o2 - o1) / (a2 - a1):
                c = not c
    return c


def main():
    src, km, out = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    rings = read_poly(src)
    # Border points every ~5 km.
    border = []
    for ring in rings:
        for i in range(len(ring)):
            (a1, o1), (a2, o2) = ring[i], ring[(i + 1) % len(ring)]
            d = math.hypot((a2 - a1) * 111, (o2 - o1) * 88)
            for k in range(max(1, int(d / 5))):
                f = k / max(1, int(d / 5))
                border.append((a1 + (a2 - a1) * f, o1 + (o2 - o1) * f))
    lats = [p[0] for r in rings for p in r]; lons = [p[1] for r in rings for p in r]
    pad_lat = km / 111 + CELL; pad_lon = km / 85 + CELL
    lat0 = math.floor((min(lats) - pad_lat) / CELL) * CELL
    lon0 = math.floor((min(lons) - pad_lon) / CELL) * CELL
    rows = int((max(lats) + pad_lat - lat0) / CELL) + 1
    cols = int((max(lons) + pad_lon - lon0) / CELL) + 1
    km2 = km * km
    keep_rows = []
    cells = 0
    for r in range(rows):
        lat = lat0 + (r + 0.5) * CELL
        k = math.cos(math.radians(lat))
        near = [(a, o) for a, o in border if abs(a - lat) * 111 <= km + 6]
        run, runs = None, []
        for c in range(cols):
            lon = lon0 + (c + 0.5) * CELL
            ok = inside(lat, lon, rings) or any(((a - lat) * 111) ** 2 + ((o - lon) * 111 * k) ** 2 <= km2 for a, o in near)
            if ok:
                cells += 1
                if run is None:
                    run = c
            elif run is not None:
                runs.append((run, c)); run = None
        if run is not None:
            runs.append((run, cols))
        keep_rows.append(runs)
    with open(out, 'w') as f:
        f.write('kentucky_region\n')
        n = 0
        for r, runs in enumerate(keep_rows):
            a, b = lat0 + r * CELL, lat0 + (r + 1) * CELL
            for c0, c1 in runs:
                o0, o1 = lon0 + c0 * CELL, lon0 + c1 * CELL
                n += 1
                f.write(f'{n}\n')
                for lo, la in ((o0, a), (o1, a), (o1, b), (o0, b), (o0, a)):
                    f.write(f'   {lo:.5f}   {la:.5f}\n')
                f.write('END\n')
        f.write('END\n')
    area = cells * (CELL * 111) * (CELL * 88)
    print(f'region: {n} rings, ~{area / 1000:.0f} thousand km² (Kentucky is 105 thousand km²)')


if __name__ == '__main__':
    main()
