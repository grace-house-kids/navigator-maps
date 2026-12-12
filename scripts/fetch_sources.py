#!/usr/bin/env python3
"""Download the three data sources for a Kentucky map build into <dir>.

    python3 scripts/fetch_sources.py sources
    python3 scripts/fetch_sources.py sources/backbone --kytc-only    (only <dir>/kytc, for the backbone)

  <dir>/osm/<state>.osm.pbf  OpenStreetMap extracts for Kentucky and its 7 neighbours (Geofabrik,
                             daily; md5-checked); build_all.sh merges them and cuts out the region
  <dir>/tiger/*.zip          US Census TIGER/Line ADDRFEAT address ranges for the counties in
                             region/region_counties.txt, newest year available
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

# GitHub runners sometimes fail with "Network is unreachable" when a host is tried over IPv6:
# resolve to IPv4 only.
import socket
_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = lambda host, port, family=0, *a, **k: _getaddrinfo(host, port, socket.AF_INET, *a, **k)
GEOFABRIK = 'https://download.geofabrik.de/north-america/us/{state}-latest.osm.pbf'
STATES = ['kentucky', 'ohio', 'indiana', 'illinois', 'missouri', 'tennessee', 'virginia', 'west-virginia']
HERE = os.path.dirname(os.path.abspath(__file__))
TIGER = 'https://www2.census.gov/geo/tiger/TIGER{year}/ADDRFEAT/'
KYTC = 'https://kygisserver.ky.gov/arcgis/rest/services/WGS84WM_Services/Ky_Speed_Limits_WGS84WM/MapServer/0/query'


def get(url, path=None, tries=6):
    import time
    for attempt in range(tries):
        if attempt:
            time.sleep(min(300, 15 * 2 ** attempt))     # network hiccups on the runner: back off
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


# State name (Geofabrik) → Census FIPS code, for the 50 states + DC.
FIPS = {'alabama': '01', 'alaska': '02', 'arizona': '04', 'arkansas': '05', 'california': '06', 'colorado': '08', 'connecticut': '09',
        'delaware': '10', 'district-of-columbia': '11', 'florida': '12', 'georgia': '13', 'hawaii': '15', 'idaho': '16', 'illinois': '17',
        'indiana': '18', 'iowa': '19', 'kansas': '20', 'kentucky': '21', 'louisiana': '22', 'maine': '23', 'maryland': '24',
        'massachusetts': '25', 'michigan': '26', 'minnesota': '27', 'mississippi': '28', 'missouri': '29', 'montana': '30',
        'nebraska': '31', 'nevada': '32', 'new-hampshire': '33', 'new-jersey': '34', 'new-mexico': '35', 'new-york': '36',
        'north-carolina': '37', 'north-dakota': '38', 'ohio': '39', 'oklahoma': '40', 'oregon': '41', 'pennsylvania': '42',
        'rhode-island': '44', 'south-carolina': '45', 'south-dakota': '46', 'tennessee': '47', 'texas': '48', 'utah': '49',
        'vermont': '50', 'virginia': '51', 'washington': '53', 'west-virginia': '54', 'wisconsin': '55', 'wyoming': '56'}


def fetch_kytc(out):
    """KYTC state road speed limits → <out>/kytc/part_*.json (old pages removed first); returns the feature count."""
    os.makedirs(os.path.join(out, 'kytc'), exist_ok=True)
    for f in os.listdir(os.path.join(out, 'kytc')):
        if f.startswith('part_'):
            os.remove(os.path.join(out, 'kytc', f))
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
    return total


def main():
    global STATES
    args = sys.argv[1:]
    # --state <name>: a single-state pack (that state's extract, all its counties' address ranges, no
    # KYTC unless it's Kentucky). Without it: the Kentucky region (Kentucky + neighbours).
    state = None
    if '--state' in args:
        i = args.index('--state'); state = args[i + 1]; del args[i:i + 2]
        if state not in FIPS:
            sys.exit(f'unknown state {state}')
        STATES = [state]
    # --band <dir> (build/state_band.py's output): also the neighbours' extracts the band reaches, and the address
    # ranges of the counties in it, so the pack works across the state line.
    band = []
    if '--band' in args:
        i = args.index('--band'); bdir = args[i + 1]; del args[i:i + 2]
        STATES = STATES + [n.strip() for n in open(os.path.join(bdir, 'neighbours.txt')) if n.strip()]
        cf = os.path.join(bdir, 'counties.txt')
        band = [c.strip() for c in open(cf) if c.strip()] if os.path.exists(cf) else []
    kytc_only = '--kytc-only' in args      # the national backbone: only Kentucky's limits (OSM has the rest)
    if kytc_only:
        args.remove('--kytc-only')
    sys.argv[1:] = args
    out = sys.argv[1]
    if kytc_only:
        print(f'KYTC: {fetch_kytc(out):,} features', flush=True)
        return
    os.makedirs(os.path.join(out, 'tiger'), exist_ok=True)
    os.makedirs(os.path.join(out, 'osm'), exist_ok=True)
    os.makedirs(os.path.join(out, 'kytc'), exist_ok=True)
    info = {'fetched': datetime.datetime.utcnow().isoformat(timespec='seconds') + 'Z'}

    print('OpenStreetMap (Geofabrik)', flush=True)
    def fetch_state(state):
        url = GEOFABRIK.format(state=state)
        pbf = os.path.join(out, 'osm', f'{state}.osm.pbf')
        _, headers = get(url, pbf, tries=10)     # Geofabrik refuses connections for a while when busy
        md5_txt, _ = get(url + '.md5')
        want = md5_txt.decode().split()[0]
        h = hashlib.md5()
        with open(pbf, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        if h.hexdigest() != want:
            raise SystemExit(f'{state}: md5 mismatch')
        print(f'  {state}: {os.path.getsize(pbf) / 1e6:.0f} MB', flush=True)
        return state, {'last_modified': headers.get('Last-Modified'), 'md5': want, 'bytes': os.path.getsize(pbf)}
    with concurrent.futures.ThreadPoolExecutor(2 if state else 4) as pool:
        info['osm'] = dict(pool.map(fetch_state, STATES))

    print('Census TIGER ADDRFEAT', flush=True)
    year = datetime.date.today().year
    counties = [] if state else [c.strip() for c in open(os.path.join(HERE, '..', 'region', 'region_counties.txt')) if c.strip()]
    for y in (year, year - 1, year - 2):
        try:
            listing, _ = get(TIGER.format(year=y))
        except Exception:           # noqa: BLE001 — that year isn't published yet
            continue
        available = set(re.findall(rf'tl_{y}_(\d{{5}})_addrfeat\.zip', listing.decode()))
        if state:
            own = sorted(c for c in available if c.startswith(FIPS[state]))
            if own:
                counties = sorted(set(own) | {c for c in band if c in available})
                break
            continue
        if sum(1 for c in counties if c in available) >= 0.9 * len(counties):
            break
    else:
        sys.exit('TIGER: no year with the region\'s counties')
    files = [f'tl_{y}_{c}_addrfeat.zip' for c in counties if c in available]
    base = TIGER.format(year=y)
    def fetch_county(n):
        try:
            get(base + n, os.path.join(out, 'tiger', n))
            with open(os.path.join(out, 'tiger', n), 'rb') as f:
                if f.read(2) != b'PK':
                    raise ValueError('not a zip')
            return 1
        except Exception as e:      # noqa: BLE001 — one county's addresses missing isn't fatal
            print(f'  skipped {n}: {e}', flush=True)
            try:
                os.remove(os.path.join(out, 'tiger', n))
            except OSError:
                pass
            return 0
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        got = sum(pool.map(fetch_county, files))
    files = files[:got] if got == len(files) else [f for f in files if os.path.exists(os.path.join(out, 'tiger', f))]
    info['tiger'] = {'year': y, 'files': len(files)}

    if state and state != 'kentucky':
        json.dump(info, open(os.path.join(out, 'sources.json'), 'w'), indent=1)
        print(json.dumps(info, indent=1))
        return

    info['kytc'] = {'features': fetch_kytc(out)}

    json.dump(info, open(os.path.join(out, 'sources.json'), 'w'), indent=1)
    print(json.dumps(info, indent=1))


if __name__ == '__main__':
    main()
