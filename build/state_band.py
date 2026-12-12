#!/usr/bin/env python3
"""A state's map area: the state plus a band reaching into its neighbours, for that state's map pack.

    python3 -I build/state_band.py <state> <km> <dir> [counties.zip]
      → <dir>/band.poly       the area, as an osmium .poly (one rectangle ring per run of grid cells, as region.py)
        <dir>/neighbours.txt  the other states the band reaches (Geofabrik names): their extracts are needed too
        <dir>/counties.txt    5-digit county FIPS whose Census address ranges are needed: the state's own counties and
                              every county whose centre is within <km> + 25 km (needs the Census county Gazetteer zip)

People who live near a state line shop, see doctors and work across it, and a map that stops at the line can't give
them street-level directions or find addresses there (found 2026-12-12). Kentucky's own map already reaches ~100 km
past its border (region.py); every other state's map gets <km> (50 km, about 30 miles). The outline is the Census
boundary (build/data/cb_2025_us_state_500k.zip, read by place_states.py); the band stops at the US border, since
Geofabrik's US extracts have nothing beyond it. Alaska and Hawaii have no US neighbours: just the state.
"""
import io
import math
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from place_states import States  # noqa: E402

CELL = 0.05
USPS = {  # Geofabrik name → USPS code (the Census boundary file's codes)
    'alabama': 'AL', 'alaska': 'AK', 'arizona': 'AZ', 'arkansas': 'AR', 'california': 'CA', 'colorado': 'CO',
    'connecticut': 'CT', 'delaware': 'DE', 'district-of-columbia': 'DC', 'florida': 'FL', 'georgia': 'GA',
    'hawaii': 'HI', 'idaho': 'ID', 'illinois': 'IL', 'indiana': 'IN', 'iowa': 'IA', 'kansas': 'KS', 'kentucky': 'KY',
    'louisiana': 'LA', 'maine': 'ME', 'maryland': 'MD', 'massachusetts': 'MA', 'michigan': 'MI', 'minnesota': 'MN',
    'mississippi': 'MS', 'missouri': 'MO', 'montana': 'MT', 'nebraska': 'NE', 'nevada': 'NV', 'new-hampshire': 'NH',
    'new-jersey': 'NJ', 'new-mexico': 'NM', 'new-york': 'NY', 'north-carolina': 'NC', 'north-dakota': 'ND',
    'ohio': 'OH', 'oklahoma': 'OK', 'oregon': 'OR', 'pennsylvania': 'PA', 'rhode-island': 'RI',
    'south-carolina': 'SC', 'south-dakota': 'SD', 'tennessee': 'TN', 'texas': 'TX', 'utah': 'UT', 'vermont': 'VT',
    'virginia': 'VA', 'washington': 'WA', 'west-virginia': 'WV', 'wisconsin': 'WI', 'wyoming': 'WY'}
NAME = {v: k for k, v in USPS.items()}
MIN_CELLS = 3          # a neighbour the band only grazes (a cell or two across a lake) isn't worth its download


def write(path, text):
    with open(path, 'w') as f:
        f.write(text)


def band_counties(gaz, code, near, ins, lat0, lon0, rows, cols):
    """5-digit FIPS of the state's own counties and of every county whose centre is within `near` km of a cell of
    the state. The Census county Gazetteer: a text file in a zip, columns separated by '|' (2025) or tabs (older)."""
    out = []
    with zipfile.ZipFile(gaz) as z:
        name = next(f for f in z.namelist() if f.endswith('.txt'))
        lines = io.TextIOWrapper(z.open(name), encoding='utf-8', errors='replace').read().splitlines()
    sep = '|' if '|' in lines[0] else '\t'
    head = [h.strip().lstrip('\ufeff') for h in lines[0].split(sep)]
    iu, ig, ia, io_ = head.index('USPS'), head.index('GEOID'), head.index('INTPTLAT'), head.index('INTPTLONG')
    for line in lines[1:]:
        f = [x.strip() for x in line.split(sep)]
        if len(f) <= max(iu, ig, ia, io_):
            continue
        if f[iu] == code:
            out.append(f[ig]); continue
        lat, lon = float(f[ia]), float(f[io_])
        k = math.cos(math.radians(lat))
        r, c = int((lat - lat0) / CELL), int((lon - lon0) / CELL)
        dr = int(near / (CELL * 111)) + 1; dc = int(near / (CELL * 111 * k)) + 1
        hit = False
        for rr in range(max(0, r - dr), min(rows, r + dr + 1)):
            for cc in range(max(0, c - dc), min(cols, c + dc + 1)):
                if ins[rr][cc]:
                    la, lo = lat0 + (rr + 0.5) * CELL, lon0 + (cc + 0.5) * CELL
                    if ((la - lat) * 111) ** 2 + ((lo - lon) * 111 * k) ** 2 <= near * near:
                        hit = True; break
            if hit:
                break
        if hit:
            out.append(f[ig])
    return sorted(out)


def main():
    state, km, out = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    gaz = sys.argv[4] if len(sys.argv) > 4 else None
    os.makedirs(out, exist_ok=True)
    code = USPS[state]
    if code in ('AK', 'HI'):
        write(os.path.join(out, 'neighbours.txt'), '')
        write(os.path.join(out, 'counties.txt'), '')
        print(f'{state}: no US neighbours, the state alone')
        return
    states = States()
    st = next(s for s in states.states if s[0] == code)
    x0, y0, x1, y1 = st[1]
    pad_lat = km / 111 + CELL; pad_lon = km / (111 * math.cos(math.radians(max(abs(y0), abs(y1))))) + CELL
    lat0 = math.floor((y0 - pad_lat) / CELL) * CELL
    lon0 = math.floor((x0 - pad_lon) / CELL) * CELL
    rows = int((y1 + pad_lat - lat0) / CELL) + 1
    cols = int((x1 + pad_lon - lon0) / CELL) + 1
    centre = lambda r, c: (lat0 + (r + 0.5) * CELL, lon0 + (c + 0.5) * CELL)
    # 1. Cells whose centre is in the state.
    ins = [[states._inside(st, *centre(r, c)) for c in range(cols)] for r in range(rows)]
    # 2. Grown by km: every cell within km of a state cell on its edge (a disc of cells around each edge cell).
    keep = [row[:] for row in ins]
    dr_max = int(km / (CELL * 111)) + 1
    for r in range(rows):
        lat = lat0 + (r + 0.5) * CELL
        cell_lon_km = CELL * 111 * math.cos(math.radians(lat))
        span = {}
        for dr in range(-dr_max, dr_max + 1):
            rest = km * km - (dr * CELL * 111) ** 2
            if rest >= 0:
                span[dr] = int(math.sqrt(rest) / cell_lon_km)
        for c in range(cols):
            if not ins[r][c]:
                continue
            if all(0 <= r + a < rows and 0 <= c + b < cols and ins[r + a][c + b] for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                continue                                   # inside, not on the edge
            for dr, w in span.items():
                rr = r + dr
                if 0 <= rr < rows:
                    row = keep[rr]
                    for cc in range(max(0, c - w), min(cols, c + w + 1)):
                        row[cc] = True
    # 3. Which states the band reaches (cells outside this state, by the Census boundaries).
    seen = {}
    for r in range(rows):
        for c in range(cols):
            if keep[r][c] and not ins[r][c]:
                s = states.state_of(*centre(r, c))
                if s and s != code and s in NAME:
                    seen[s] = seen.get(s, 0) + 1
    neighbours = sorted(NAME[s] for s, n in seen.items() if n >= MIN_CELLS)
    write(os.path.join(out, 'neighbours.txt'), ''.join(n + '\n' for n in neighbours))
    # 4. The area as rectangle rings, one per run of kept cells in a grid row.
    lines = [f'{state}_band']
    n = 0; cells = 0
    for r in range(rows):
        a, b = lat0 + r * CELL, lat0 + (r + 1) * CELL
        c = 0
        while c < cols:
            if not keep[r][c]:
                c += 1
                continue
            c0 = c
            while c < cols and keep[r][c]:
                c += 1
            cells += c - c0
            o0, o1 = lon0 + c0 * CELL, lon0 + c * CELL
            n += 1
            lines.append(str(n))
            lines += [f'   {lo:.5f}   {la:.5f}' for lo, la in ((o0, a), (o1, a), (o1, b), (o0, b), (o0, a))]
            lines.append('END')
    lines.append('END')
    write(os.path.join(out, 'band.poly'), '\n'.join(lines) + '\n')
    # 5. Counties: the state's own, and every county whose centre is within km + 25 km of the state.
    counties = []
    if gaz and os.path.exists(gaz):
        try:
            counties = band_counties(gaz, code, km + 25, ins, lat0, lon0, rows, cols)
        except Exception as e:  # noqa: BLE001 — the band's own addresses still come from OpenStreetMap
            print(f'county list unreadable ({e}): the state\'s own counties only')
            counties = []
    write(os.path.join(out, 'counties.txt'), ''.join(c + '\n' for c in sorted(counties)))
    area = cells * (CELL * 111) ** 2 * math.cos(math.radians((y0 + y1) / 2))
    print(f'{state}: {n} rings, ~{area / 1000:.0f} thousand km², neighbours {" ".join(neighbours) or "none"}'
          + (f', {len(counties)} counties' if counties else ''))


if __name__ == '__main__':
    main()
