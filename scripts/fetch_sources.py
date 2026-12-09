#!/usr/bin/env python3
"""Download the three data sources for a Kentucky map build into <dir>.

    python3 scripts/fetch_sources.py sources

  <dir>/kentucky.osm.pbf     OpenStreetMap extract (Geofabrik, daily; md5-checked)
  <dir>/tiger/*.zip          US Census TIGER/Line ADDRFEAT address ranges, newest year available
  <dir>/kytc/part_*.json     Kentucky Transportation Cabinet state road speed limits (ArcGIS, CC0)
  <dir>/sources.json         what was fetched and when
"""
import concurrent.futures
import datetime
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request

UA = {'User-Agent': 'navigator-maps-build (github actions)'}
GEOFABRIK = 'https://download.geofabrik.de/north-america/us/kentucky-latest.osm.pbf'
TIGER = 'https://www2.census.gov/geo/tiger/TIGER{year}/ADDRFEAT/'
KYTC = 'https://kygisserver.ky.gov/arcgis/rest/services/WGS84WM_Services/Ky_Speed_Limits_WGS84WM/MapServer/0/query'


def get(url, path=None, tries=4):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=120) as r:
                if path is None:
                    return r.read(), r.headers
                with open(path + '.part', 'wb') as f:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                os.replace(path + '.part', path)
                return None, r.headers
        except Exception as e:      # noqa: BLE001 — retry network errors
            if attempt == tries - 1:
                raise
            print(f'  retry {url}: {e}', flush=True)


def main():
    out = sys.argv[1]
    os.makedirs(os.path.join(out, 'tiger'), exist_ok=True)
    os.makedirs(os.path.join(out, 'kytc'), exist_ok=True)
    info = {'fetched': datetime.datetime.utcnow().isoformat(timespec='seconds') + 'Z'}

    print('OpenStreetMap (Geofabrik)', flush=True)
    pbf = os.path.join(out, 'kentucky.osm.pbf')
    _, headers = get(GEOFABRIK, pbf)
    md5_txt, _ = get(GEOFABRIK + '.md5')
    want = md5_txt.decode().split()[0]
    h = hashlib.md5()
    with open(pbf, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    if h.hexdigest() != want:
        sys.exit(f'OSM extract md5 mismatch: {h.hexdigest()} != {want}')
    info['osm'] = {'url': GEOFABRIK, 'last_modified': headers.get('Last-Modified'), 'md5': want,
                   'bytes': os.path.getsize(pbf)}

    print('Census TIGER ADDRFEAT', flush=True)
    year = datetime.date.today().year
    files = []
    for y in (year, year - 1, year - 2):
        try:
            listing, _ = get(TIGER.format(year=y))
        except Exception:           # noqa: BLE001 — that year isn't published yet
            continue
        files = sorted(set(re.findall(rf'tl_{y}_21\d{{3}}_addrfeat\.zip', listing.decode())))
        if len(files) >= 100:
            break
    if len(files) < 100:
        sys.exit(f'TIGER: only {len(files)} Kentucky county files found')
    base = TIGER.format(year=y)
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda n: get(base + n, os.path.join(out, 'tiger', n)), files))
    info['tiger'] = {'year': y, 'files': len(files)}

    print('KYTC speed limits', flush=True)
    offset = 0; total = 0
    while True:
        q = urllib.parse.urlencode({
            'where': '1=1', 'outFields': 'RT_UNIQUE,RT_DESCR,BEGIN_MP,END_MP,SPEEDLIM,CNTY_NAME,OBJECTID',
            'orderByFields': 'OBJECTID', 'resultOffset': offset, 'resultRecordCount': 1000,
            'outSR': 4326, 'returnGeometry': 'true', 'f': 'json'})
        body, _ = get(f'{KYTC}?{q}')
        page = json.loads(body)
        if 'error' in page:
            sys.exit(f'KYTC error: {page["error"]}')
        n = len(page.get('features', []))
        if not n:
            break
        with open(os.path.join(out, 'kytc', f'part_{offset}.json'), 'wb') as f:
            f.write(body)
        total += n; offset += n
        if n < 1000:
            break
    if total < 5000:
        sys.exit(f'KYTC: only {total} features')
    info['kytc'] = {'features': total}

    json.dump(info, open(os.path.join(out, 'sources.json'), 'w'), indent=1)
    print(json.dumps(info, indent=1))


if __name__ == '__main__':
    main()
