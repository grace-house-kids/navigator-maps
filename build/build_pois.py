#!/usr/bin/env python3
"""Businesses and places to search for (Walmart, gas, food, pharmacy...) → pois.bin + pois.json.

    python3 -I build/build_pois.py osm/kentucky-261207.osm.pbf out/kentucky

Run after build_data.py (uses places.json for "near <town>").

From OSM nodes and ways (way = centroid of its outline) with shop/amenity/tourism/leisure/healthcare
tags. Named ones are all kept; unnamed ones only where the type is what you'd search for (gas
stations, EV chargers, ATMs). Each POI gets a search key line: its name, brand and the words for
its type ("gas station fuel"), normalised like the phone's query.

pois.json: {"cats": [label, ...]}
pois.bin:  '<4sIIIII' NAVP, version, count, name-text bytes, key-text bytes, 0;
           i32 lat[n], i32 lon[n], u16 place[n], u8 cat[n] (+pad to 4), u32 nameOff[n+1],
           name text (utf-8), key text (ASCII, one '\\n'-terminated line per POI)
"""
import array
import collections
import json
import math
import os
import re
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_data import parse_tags, run   # noqa: E402

E6 = 1_000_000

# (tag, value) → (label, extra search words). Order matters only for labels.
CATS = {
    ('amenity', 'fuel'): ('Gas station', 'gas station fuel petrol'),
    ('amenity', 'charging_station'): ('EV charging', 'ev charging charger electric'),
    ('amenity', 'fast_food'): ('Fast food', 'fast food food'),
    ('amenity', 'restaurant'): ('Restaurant', 'restaurant food dinner'),
    ('amenity', 'cafe'): ('Coffee', 'coffee cafe'),
    ('amenity', 'ice_cream'): ('Ice cream', 'ice cream'),
    ('amenity', 'bar'): ('Bar', 'bar'), ('amenity', 'pub'): ('Bar', 'bar pub'),
    ('amenity', 'bank'): ('Bank', 'bank'),
    ('amenity', 'atm'): ('ATM', 'atm cash'),
    ('amenity', 'pharmacy'): ('Pharmacy', 'pharmacy drug store'),
    ('amenity', 'hospital'): ('Hospital', 'hospital emergency er'),
    ('amenity', 'clinic'): ('Clinic', 'clinic urgent care'),
    ('amenity', 'doctors'): ('Doctor', 'doctor'),
    ('amenity', 'dentist'): ('Dentist', 'dentist'),
    ('amenity', 'veterinary'): ('Vet', 'vet veterinary'),
    ('amenity', 'post_office'): ('Post office', 'post office mail usps'),
    ('amenity', 'library'): ('Library', 'library'),
    ('amenity', 'police'): ('Police', 'police'),
    ('amenity', 'fire_station'): ('Fire station', 'fire station'),
    ('amenity', 'townhall'): ('City hall', 'city hall town hall'),
    ('amenity', 'courthouse'): ('Courthouse', 'courthouse court'),
    ('amenity', 'place_of_worship'): ('Church', 'church'),
    ('amenity', 'school'): ('School', 'school'),
    ('amenity', 'college'): ('College', 'college'), ('amenity', 'university'): ('University', 'university college'),
    ('amenity', 'car_wash'): ('Car wash', 'car wash'),
    ('amenity', 'cinema'): ('Cinema', 'cinema movies theater'),
    ('amenity', 'theatre'): ('Theater', 'theater'),
    ('amenity', 'grave_yard'): ('Cemetery', 'cemetery'),
    ('amenity', 'marketplace'): ('Market', 'market'),
    ('amenity', 'community_centre'): ('Community center', 'community center'),
    ('amenity', 'parking'): ('Parking', 'parking'),
    ('shop', 'supermarket'): ('Grocery', 'grocery supermarket food'),
    ('shop', 'convenience'): ('Convenience store', 'convenience store'),
    ('shop', 'department_store'): ('Department store', 'department store'),
    ('shop', 'variety_store'): ('Dollar store', 'dollar store variety'),
    ('shop', 'hardware'): ('Hardware', 'hardware'), ('shop', 'doityourself'): ('Hardware', 'hardware home improvement'),
    ('shop', 'car_repair'): ('Auto repair', 'auto repair mechanic'),
    ('shop', 'car_parts'): ('Auto parts', 'auto parts'),
    ('shop', 'tyres'): ('Tires', 'tires tyres'),
    ('shop', 'car'): ('Car dealer', 'car dealer'),
    ('shop', 'mall'): ('Mall', 'mall shopping'),
    ('shop', 'clothes'): ('Clothing', 'clothing clothes'),
    ('shop', 'alcohol'): ('Liquor store', 'liquor store alcohol'),
    ('shop', 'farm'): ('Farm store', 'farm'),
    ('tourism', 'hotel'): ('Hotel', 'hotel motel lodging'), ('tourism', 'motel'): ('Motel', 'motel hotel lodging'),
    ('tourism', 'attraction'): ('Attraction', 'attraction'),
    ('tourism', 'museum'): ('Museum', 'museum'),
    ('tourism', 'camp_site'): ('Campground', 'campground camping'),
    ('tourism', 'viewpoint'): ('Viewpoint', 'viewpoint'),
    ('leisure', 'park'): ('Park', 'park'),
    ('leisure', 'golf_course'): ('Golf course', 'golf'),
    ('leisure', 'stadium'): ('Stadium', 'stadium'),
    ('leisure', 'sports_centre'): ('Sports center', 'sports gym'),
    ('leisure', 'fitness_centre'): ('Gym', 'gym fitness'),
}
UNNAMED_OK = {('amenity', 'fuel'), ('amenity', 'charging_station'), ('amenity', 'atm')}


def norm(s):
    """Must match normPoi() in app/js/pois.js."""
    s = s.lower().replace('&', ' and ')
    s = re.sub(r"[.'’`]", '', s)
    return re.sub(r'[^a-z0-9]+', ' ', s).strip()


def category(tags):
    for k in ('amenity', 'shop', 'tourism', 'leisure'):
        v = tags.get(k)
        if v and (k, v) in CATS:
            return (k, v)
    if tags.get('shop'):
        return ('shop', '*')
    if tags.get('healthcare'):
        return ('healthcare', '*')
    return None


def main():
    pbf, out = sys.argv[1], sys.argv[2]
    work = os.path.join(out, '_work')
    os.makedirs(work, exist_ok=True)
    t0 = time.time()
    flt = os.path.join(work, 'poi.osm.pbf'); opl = os.path.join(work, 'poi.opl')
    run('osmium', 'tags-filter', '-O', '-o', flt, pbf, 'nw/shop', 'nw/amenity', 'nw/tourism', 'nw/leisure', 'nw/healthcare')
    run('osmium', 'add-locations-to-ways', '-O', '-f', 'opl', '-o', opl, flt)

    labels = []; label_id = {}
    def cat_id(label):
        if label not in label_id:
            label_id[label] = len(labels); labels.append(label)
        return label_id[label]

    coord = re.compile(r'x(-?[\d.]+)y(-?[\d.]+)')
    pois = []
    seen = set()
    for line in open(opl, encoding='utf-8'):
        if line[0] not in 'nw' or ' T' not in line:
            continue
        parts = line.rstrip('\n').split(' ')
        tags = {}; lat = lon = None
        for p in parts[1:]:
            if p.startswith('T'):
                tags = parse_tags(p[1:])
            elif line[0] == 'n' and p.startswith('x') and len(p) > 1:
                lon = float(p[1:])
            elif line[0] == 'n' and p.startswith('y') and len(p) > 1:
                lat = float(p[1:])
            elif line[0] == 'w' and p.startswith('N'):
                pts = [(float(y), float(x)) for x, y in coord.findall(p)]
                if len(pts) > 1 and pts[0] == pts[-1]:
                    pts = pts[:-1]
                if pts:
                    lat = sum(q[0] for q in pts) / len(pts); lon = sum(q[1] for q in pts) / len(pts)
        if lat is None:
            continue
        c = category(tags)
        if not c:
            continue
        name = (tags.get('name') or '').strip()
        brand = (tags.get('brand') or '').strip()
        if not name and c not in UNNAMED_OK:
            continue
        if c in CATS:
            label, words = CATS[c]
        elif c[0] == 'shop':
            label, words = tags['shop'].replace('_', ' ').capitalize(), tags['shop'].replace('_', ' ') + ' shop store'
        else:
            label, words = 'Health', 'health ' + tags['healthcare'].replace('_', ' ')
        if c == ('amenity', 'parking') and not name:
            continue
        display = name or brand or label
        key = ' '.join(x for x in (norm(display), norm(brand) if brand and norm(brand) not in norm(display) else '', words) if x)
        dup = (norm(display), round(lat, 3), round(lon, 3))      # same place mapped as node + building
        if dup in seen:
            continue
        seen.add(dup)
        pois.append((display, key, cat_id(label), lat, lon))
    print(f'   {len(pois):,} places, {len(labels)} types')

    places = json.load(open(os.path.join(out, 'places.json'), encoding='utf-8'))
    grid = collections.defaultdict(list)
    for i, p in enumerate(places):
        grid[(int(p['lat'] * 5), int(p['lon'] * 5))].append(i)
    TOWNISH = ('city', 'town', 'village')
    def near_town(lat, lon):
        """Nearest city/town/village within ~10 km (what people call the place), else nearest place."""
        best, bd, town, td = 0xFFFF, 1e18, 0xFFFF, (10000 / 111000) ** 2
        k = math.cos(math.radians(lat))
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for i in grid.get((int(lat * 5) + dy, int(lon * 5) + dx), ()):
                    d = (places[i]['lat'] - lat) ** 2 + ((places[i]['lon'] - lon) * k) ** 2
                    if d < bd:
                        best, bd = i, d
                    if places[i]['t'] in TOWNISH and d < td:
                        town, td = i, d
        return town if town != 0xFFFF else best

    n = len(pois)
    lat = array.array('i', (round(p[3] * E6) for p in pois))
    lon = array.array('i', (round(p[4] * E6) for p in pois))
    place = array.array('H', (near_town(p[3], p[4]) for p in pois))
    cat = array.array('B', (p[2] for p in pois))
    name_blob = bytearray(); name_off = array.array('I', [0])
    for p in pois:
        name_blob += p[0].encode('utf-8'); name_off.append(len(name_blob))
    keys = ''.join(p[1] + '\n' for p in pois).encode('ascii', 'replace')
    with open(os.path.join(out, 'pois.bin'), 'wb') as f:
        f.write(struct.pack('<4sIIIII', b'NAVP', 1, n, len(name_blob), len(keys), 0))
        lat.tofile(f); lon.tofile(f); place.tofile(f)
        if n % 2:
            f.write(b'\0\0')
        cat.tofile(f)
        f.write(b'\0' * ((4 - n % 4) % 4))
        name_off.tofile(f)
        f.write(name_blob)
        f.write(keys)
    json.dump({'version': 1, 'cats': labels}, open(os.path.join(out, 'pois.json'), 'w'), separators=(',', ':'))
    print(f'pois.bin {os.path.getsize(os.path.join(out, "pois.bin")) / 1e6:.1f} MB; {time.time() - t0:.0f} s')


if __name__ == '__main__':
    main()
