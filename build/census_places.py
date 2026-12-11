#!/usr/bin/env python3
"""Towns OpenStreetMap has no place node for, from the Census place list (build/data/2025_Gaz_place_national.zip:
every incorporated place and census-designated place, with its state and centre). Fort Knox, KY is
mapped in OSM only as a military area, so "Fort Knox" found nothing; the Census has it as a CDP.

A Census place is added when the map already has an OSM place within 15 km (the area is covered)
and no OSM place within 10 km has the same name (or one name starts with the other: Census
"Lexington-Fayette" vs OSM "Lexington"). Added places: {n, t ('town' incorporated, 'village' CDP),
lat, lon, p: 0, c: '', s, src: 'census'}, plus v when a snap function finds a nearby intersection.

    python3 -I build/census_places.py <region> places.json   # append the region's missing towns to an existing file
"""
import io
import json
import math
import os
import re
import sys
import unicodedata
import zipfile

ZIP = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', '2025_Gaz_place_national.zip')
SUFFIX = re.compile(r'\s+(CDP|city|town|village|borough|municipality|urban county|metro government|'
                    r'consolidated government|unified government|city and borough|comunidad|zona urbana|'
                    r'metropolitan government|government|corporation)$', re.I)
CELL = 0.2       # degrees, for the neighbour grid
# Map region (pack folder name) → its state: each map only gets its own state's Census towns (the
# Kentucky map reaches into its neighbours, whose towns come from their own maps).
STATE_OF_REGION = {
    'alabama': 'AL', 'alaska': 'AK', 'arizona': 'AZ', 'arkansas': 'AR', 'california': 'CA', 'colorado': 'CO',
    'connecticut': 'CT', 'delaware': 'DE', 'district-of-columbia': 'DC', 'florida': 'FL', 'georgia': 'GA',
    'hawaii': 'HI', 'idaho': 'ID', 'illinois': 'IL', 'indiana': 'IN', 'iowa': 'IA', 'kansas': 'KS',
    'kentucky': 'KY', 'louisiana': 'LA', 'maine': 'ME', 'maryland': 'MD', 'massachusetts': 'MA',
    'michigan': 'MI', 'minnesota': 'MN', 'mississippi': 'MS', 'missouri': 'MO', 'montana': 'MT',
    'nebraska': 'NE', 'nevada': 'NV', 'new-hampshire': 'NH', 'new-jersey': 'NJ', 'new-mexico': 'NM',
    'new-york': 'NY', 'north-carolina': 'NC', 'north-dakota': 'ND', 'ohio': 'OH', 'oklahoma': 'OK',
    'oregon': 'OR', 'pennsylvania': 'PA', 'rhode-island': 'RI', 'south-carolina': 'SC',
    'south-dakota': 'SD', 'tennessee': 'TN', 'texas': 'TX', 'utah': 'UT', 'vermont': 'VT',
    'virginia': 'VA', 'washington': 'WA', 'west-virginia': 'WV', 'wisconsin': 'WI', 'wyoming': 'WY'}


def census():
    with zipfile.ZipFile(ZIP) as z:
        name = next(n for n in z.namelist() if n.endswith('.txt'))
        lines = io.TextIOWrapper(z.open(name), encoding='utf-8', errors='replace').read().splitlines()
    head = lines[0].split('|')
    col = {h.strip(): i for i, h in enumerate(head)}
    out = []
    for line in lines[1:]:
        f = line.split('|')
        raw = f[col['NAME']].strip()
        if '(balance)' in raw or '/' in raw:
            continue
        n = raw
        while True:
            m = SUFFIX.search(n)
            if not m:
                break
            n = n[:m.start()]
        n = re.sub(r'\s*\([^)]*\)', '', n)              # "Centerville (Thurman)" → "Centerville"
        cdp = raw.endswith(' CDP')
        out.append({'n': n.strip(), 't': 'village' if cdp else 'town', 'lat': round(float(f[col['INTPTLAT']]), 5),
                    'lon': round(float(f[col['INTPTLONG']].strip()), 5), 's': f[col['USPS']]})
    return out


def _norm(n):
    # Accents and Hawaiian ʻokina/apostrophes don't split words: "ʻEleʻele" = "Eleele", "Bailey's" = "Baileys".
    n = ''.join(ch for ch in unicodedata.normalize('NFKD', n) if not unicodedata.combining(ch))
    n = re.sub(r"[ʻʼ'’`]", '', n)
    n = n.lower().replace('saint ', 'st ').replace('st. ', 'st ').replace('mount ', 'mt ').replace('mt. ', 'mt ')
    words = re.sub(r'[^a-z0-9 ]', ' ', n).split()
    # Spelling variants: Middlesborough/Middlesboro, Pittsburgh/Pittsburg.
    return [re.sub(r'burgh$', 'burg', re.sub(r'borough$', 'boro', w)) for w in words]


def _km(a, b):
    return math.hypot(a['lat'] - b['lat'], (a['lon'] - b['lon']) * math.cos(math.radians(a['lat']))) * 111.2


def missing(places, states=None):
    """Census places to add to this map's places (see the module notes). states: only these USPS codes."""
    grid = {}
    for p in places:
        grid.setdefault((math.floor(p['lat'] / CELL), math.floor(p['lon'] / CELL)), []).append(p)
    lo_lat = min(p['lat'] for p in places) - 0.2; hi_lat = max(p['lat'] for p in places) + 0.2
    lo_lon = min(p['lon'] for p in places) - 0.2; hi_lon = max(p['lon'] for p in places) + 0.2
    out = []
    for c in census():
        if states and c['s'] not in states:
            continue
        if not (lo_lat <= c['lat'] <= hi_lat and lo_lon <= c['lon'] <= hi_lon):
            continue
        gy, gx = math.floor(c['lat'] / CELL), math.floor(c['lon'] / CELL)
        near = [p for dy in (-1, 0, 1) for dx in (-1, 0, 1) for p in grid.get((gy + dy, gx + dx), ())]
        if not any(_km(c, p) < 15 for p in near):
            continue                                    # outside what this map covers
        cn = _norm(c['n'])
        if not cn:
            continue
        same = False
        for p in near:
            if _km(c, p) >= 10:
                continue
            pn = _norm(p['n'])
            k = min(len(cn), len(pn))
            if k and cn[:k] == pn[:k]:
                same = True
                break
        if not same:
            out.append({'n': c['n'], 't': c['t'], 'lat': c['lat'], 'lon': c['lon'], 'p': 0, 'c': '', 's': c['s'], 'src': 'census'})
    return out


def main():
    region, path = sys.argv[1], sys.argv[2]
    if region not in STATE_OF_REGION:
        sys.exit(f'{region}: not a state map')
    if True:
        places = json.load(open(path, encoding='utf-8'))
        places = [p for p in places if p.get('src') != 'census']        # re-runnable
        add = missing(places, {STATE_OF_REGION[region]})
        places += add                                   # appended: existing place numbers stay the same
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(places, f, separators=(',', ':'), ensure_ascii=False)
        os.replace(path + '.tmp', path)
        print(f'{path}: +{len(add)} Census places', ', '.join(f"{p['n']}, {p['s']}" for p in add[:6]))


if __name__ == '__main__':
    main()
