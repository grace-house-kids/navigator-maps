#!/usr/bin/env python3
"""Turn a Geofabrik .osm.pbf extract into the Navigator's SD-card data.

    python3 -I build/build_data.py osm/kentucky-latest.osm.pbf out/kentucky

Needs `osmium` (Homebrew osmium-tool) on PATH. Pure-Python otherwise (no numpy).

Output files (all little-endian), described in FORMAT.md:
  graph.bin     routing graph: intersections + directed edges with travel times
  segments.bin  road pieces between intersections: class, name, length, shape
  names.bin     road names
  tiles.bin/.idx  road shapes bucketed into a lat/lon grid, for drawing
  places.json   cities / towns / villages with their nearest intersection and state ('s')
  meta.json     sizes, bounds, build date, attribution
"""
import array
import json
import math
import os
import struct
import subprocess
import sys
import time

# Drivable road classes, in drawing/importance order. Value = (class id, default speed mph).
CLASSES = {
    'motorway': (0, 65), 'motorway_link': (1, 40),
    'trunk': (2, 55), 'trunk_link': (3, 35),
    'primary': (4, 45), 'primary_link': (5, 30),
    'secondary': (6, 40), 'secondary_link': (7, 30),
    'tertiary': (8, 35), 'tertiary_link': (9, 25),
    'unclassified': (10, 30), 'residential': (11, 25), 'living_street': (12, 15),
}
PLACE_TYPES = ('city', 'town', 'village', 'hamlet', 'suburb')
E6 = 1_000_000
TILE_DEG = 0.05                      # ~5.5 km x 4.4 km in Kentucky
TILE_Q = 4                           # tile points in units of 4 microdegrees (int16: ±0.13°)
MAGIC = {'graph': b'NAVG', 'seg': b'NAVS', 'names': b'NAVN', 'tiles': b'NAVT'}
VERSION = 1


def run(*cmd):
    print('  $', ' '.join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def haversine(lat1, lon1, lat2, lon2):
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def parse_speed(tag, default_mph):
    """OSM maxspeed → metres/second. Bare numbers are km/h; '45 mph' is mph."""
    if tag:
        t = tag.strip().lower()
        try:
            if t.endswith('mph'):
                return float(t[:-3]) * 0.44704
            return float(t.split()[0]) / 3.6
        except ValueError:
            pass
    return default_mph * 0.44704


def unescape_opl(s):
    """OPL escapes special characters as %hex%."""
    if '%' not in s:
        return s
    out, i = [], 0
    while i < len(s):
        if s[i] == '%':
            j = s.index('%', i + 1)
            out.append(chr(int(s[i + 1:j], 16)))
            i = j + 1
        else:
            out.append(s[i])
            i += 1
    return ''.join(out)


def parse_tags(field):
    tags = {}
    if field:
        for kv in field.split(','):
            if '=' in kv:
                k, v = kv.split('=', 1)
                tags[unescape_opl(k)] = unescape_opl(v)
    return tags


def read_ways(opl_path):
    """Yield (way_id, tags, [(node_id, lat, lon), ...]) from an OPL file with node locations."""
    with open(opl_path, encoding='utf-8') as f:
        for line in f:
            if not line.startswith('w'):
                continue
            parts = line.rstrip('\n').split(' ')
            wid = int(parts[0][1:])
            tags, nodes = {}, []
            for p in parts[1:]:
                if p.startswith('T'):
                    tags = parse_tags(p[1:])
                elif p.startswith('N'):
                    for ref in p[1:].split(','):
                        if not ref:
                            continue
                        # n123x-84.5y38.0
                        xi = ref.index('x')
                        yi = ref.index('y')
                        if ref[xi + 1:yi] == '':
                            continue  # node without location (outside the extract)
                        nodes.append((int(ref[1:xi]), float(ref[yi + 1:]), float(ref[xi + 1:yi])))
            yield wid, tags, nodes


# Who may drive a way: the most specific of motorcar, motor_vehicle, vehicle, access decides (so
# access=no + motor_vehicle=yes is drivable). Ways only for farm/forest/emergency/bus traffic, by permit, or
# marked disused/abandoned are left out of routing.
CAR_DENY = {'no', 'private', 'agricultural', 'forestry', 'agricultural;forestry', 'emergency', 'psv', 'bus', 'permit',
            'military', 'official'}


def car_allowed(tags):
    if tags.get('area') == 'yes' or tags.get('disused') == 'yes' or tags.get('abandoned') == 'yes':
        return False
    for key in ('motorcar', 'motor_vehicle', 'vehicle', 'access'):
        v = tags.get(key)
        if v is not None:
            return v.split(';')[0].strip() not in CAR_DENY
    return True


# Barriers across a road (OSM node barrier=*): cars pass these unless the node says otherwise (as in OSRM's
# car profile); every other barrier (bollard, block, jersey_barrier, chain, ...) stops a car.
BARRIER_PASS = {'gate', 'lift_gate', 'swing_gate', 'cattle_grid', 'border_control', 'toll_booth', 'sally_port',
                'entrance', 'height_restrictor', 'arch', 'coupure', 'no'}


def barrier_blocks(tags):
    b = tags.get('barrier')
    if not b:
        return False
    for key in ('motorcar', 'motor_vehicle', 'vehicle', 'access'):
        v = tags.get(key)
        if v is not None:
            return v.split(';')[0].strip() in CAR_DENY
    return b not in BARRIER_PASS


def blocking_barriers(roads_pbf, opl):
    """OSM ids of barrier nodes on the roads that a car can't pass (see barrier_blocks)."""
    run('osmium', 'tags-filter', '--overwrite', '-f', 'opl', '-o', opl, roads_pbf, 'n/barrier')
    out = set()
    with open(opl, encoding='utf-8') as f:
        for line in f:
            if not line.startswith('n'):
                continue
            parts = line.rstrip('\n').split(' ')
            tags = {}
            for p in parts:
                if p.startswith('T'):
                    tags = parse_tags(p[1:])
            if barrier_blocks(tags):
                out.add(int(parts[0][1:]))
    return out


def drivable(tags, nodes):
    """A way the routing graph uses (the same test everywhere the way splitting is replayed)."""
    return tags.get('highway') in CLASSES and len(nodes) >= 2 and car_allowed(tags)


def replay_split(opl):
    """For scripts that replay this build's way splitting (speeds, lanes, exits): (vertex_ids, blocked), the
    OSM nodes where ways are cut into pieces and the blocking barriers among them (saved by the build)."""
    use = {}
    for _, tags, nodes in read_ways(opl):
        if drivable(tags, nodes):
            for i, (nid, _, _) in enumerate(nodes):
                use[nid] = use.get(nid, 0) + (2 if i in (0, len(nodes) - 1) else 1)
    vertex_ids = {nid for nid, c in use.items() if c >= 2}
    blocked = set()
    path = os.path.join(os.path.dirname(opl), 'blocked_nodes.bin')
    if os.path.exists(path):
        a = array.array('q'); a.frombytes(open(path, 'rb').read()); blocked = set(a)
    return vertex_ids | blocked, blocked


def keep_piece(piece, length, blocked):
    """Does the build keep this piece as a segment? (Same rule as main(): a piece that starts and ends at one
    node is dropped when it's tiny, unless a blocking barrier gives its ends vertices of their own.)"""
    return piece[0][0] != piece[-1][0] or length > 1 or piece[0][0] in blocked or piece[-1][0] in blocked


MAJOR = ('motorway', 'motorway_link', 'trunk', 'trunk_link', 'primary', 'primary_link')
MAJOR_ONLY = False


# Waiting time per stop (seconds): averages over green and red, light and heavy traffic.
SIGNAL_S = 20          # highway=traffic_signals
CROSSING_S = 8         # signalled pedestrian crossing (highway=crossing + crossing=traffic_signals)
STOP_S = 8             # highway=stop
JUNCTION_S = 5         # any junction on a town road (primary and below; not at a light or stop sign)
SAME_STOP_M = 60       # delay nodes closer than this along the way are one stop (divided-road crossings)


def node_delays(roads_pbf, opl):
    """OSM node id → waiting seconds, for lights, stop signs and signalled crossings on the roads."""
    run('osmium', 'tags-filter', '--overwrite', '-f', 'opl', '-o', opl, roads_pbf,
        'n/highway=traffic_signals,stop,crossing')
    out = {}
    with open(opl, encoding='utf-8') as f:
        for line in f:
            if not line.startswith('n'):
                continue
            parts = line.rstrip('\n').split(' ')
            tags = {}
            for p in parts:
                if p.startswith('T'):
                    tags = parse_tags(p[1:])
            hw = tags.get('highway')
            sec = SIGNAL_S if hw == 'traffic_signals' else STOP_S if hw == 'stop' else \
                CROSSING_S if hw == 'crossing' and tags.get('crossing') == 'traffic_signals' else 0
            if sec:
                out[int(parts[0][1:])] = sec
    return out


def read_restrictions(pbf, opl):
    """OSM turn restrictions for cars: [(kind 'no'|'only', from way, via node, to way)]. Restrictions via
    a way (rather than a node) are skipped."""
    run('osmium', 'tags-filter', '--overwrite', '-R', '-f', 'opl', '-o', opl, pbf, 'r/type=restriction')
    out = []
    with open(opl, encoding='utf-8') as f:
        for line in f:
            if not line.startswith('r'):
                continue
            tags = {}; members = ''
            for p in line.rstrip('\n').split(' '):
                if p.startswith('T'):
                    tags = parse_tags(p[1:])
                elif p.startswith('M'):
                    members = p[1:]
            kind = tags.get('restriction:motorcar') or tags.get('restriction:motor_vehicle') or tags.get('restriction') or ''
            if any(x in tags.get('except', '') for x in ('motorcar', 'motor_vehicle')) or 'restriction:conditional' in tags:
                continue
            prefix = kind.split('_')[0]
            if prefix not in ('no', 'only') or kind == 'no_entry' or kind == 'no_exit':
                continue
            frm = via = to = None
            for m in members.split(','):
                if '@' not in m:
                    continue
                ref, role = m.split('@', 1)
                if role == 'from' and ref[0] == 'w' and frm is None: frm = int(ref[1:])
                elif role == 'to' and ref[0] == 'w' and to is None: to = int(ref[1:])
                elif role == 'via':
                    via = int(ref[1:]) if ref[0] == 'n' else -1
            if frm and to and via and via > 0:
                out.append((prefix, frm, via, to))
    return out


def write_turns(out, restrictions, way_pieces, vindex, newid, offsets, e_seg):
    """turns.bin: banned (arriving edge, leaving edge) pairs. 'no_left_turn' etc. ban one pair;
    'only_straight_on' etc. ban every other way out of the junction.

    '<4sII' NAVT, version 1, n; u32 from[n] (sorted), u32 to[n]
    """
    edge_of = {}
    for v in range(len(offsets) - 1):
        for e in range(offsets[v], offsets[v + 1]):
            edge_of[e_seg[e]] = e
    banned = set(); used = 0
    for kind, fw, via, tw in restrictions:
        vv = vindex.get(via)
        if vv is None:
            continue
        a = None; b = None
        for s_, first, last in way_pieces.get(fw, ()):
            if last == via and first != via: a = edge_of.get(s_)                       # forward into via
            elif first == via and last != via: a = edge_of.get(s_ | (1 << 31))         # backward into via
        for s_, first, last in way_pieces.get(tw, ()):
            if first == via and last != via: b = edge_of.get(s_)
            elif last == via and first != via: b = edge_of.get(s_ | (1 << 31))
        if a is None or b is None:
            continue
        v = newid[vv]
        if kind == 'no':
            banned.add((a, b))
        else:
            for f in range(offsets[v], offsets[v + 1]):
                if f != b:
                    banned.add((a, f))
        used += 1
    pairs = sorted(banned)
    with open(os.path.join(out, 'turns.bin'), 'wb') as f:
        f.write(struct.pack('<4sII', b'NAVT', 1, len(pairs)))
        array.array('I', [p[0] for p in pairs]).tofile(f)
        array.array('I', [p[1] for p in pairs]).tofile(f)
    print(f'   turns.bin: {used} of {len(restrictions)} restrictions → {len(pairs)} banned turns')


def piece_delay(piece, delays):
    """Waiting along a piece travelled first → last node (the first node belongs to the previous piece):
    (seconds, 1 if the last node is a stop). Stops within SAME_STOP_M of the previous one count once,
    including across a short piece between the two halves of a divided road."""
    total = 0.0; last = None; along = 0.0; end = 0
    if piece[0][0] in delays:
        last = 0.0
    for k in range(1, len(piece)):
        along += haversine(piece[k - 1][1], piece[k - 1][2], piece[k][1], piece[k][2])
        sec = delays.get(piece[k][0])
        if sec:
            if last is None or along - last > SAME_STOP_M:
                total += sec
            last = along
            if k == len(piece) - 1:
                end = 1
    return total, end


def largest_scc(nv, seg_from, seg_to, seg_oneway):
    """Vertices of the largest strongly connected component (iterative Kosaraju), as a bytearray mask."""
    fwd = [[] for _ in range(nv)]; back = [[] for _ in range(nv)]
    for s, (a, b) in enumerate(zip(seg_from, seg_to)):
        if seg_oneway[s] >= 0: fwd[a].append(b); back[b].append(a)
        if seg_oneway[s] <= 0: fwd[b].append(a); back[a].append(b)
    seen = bytearray(nv); order = []
    for r in range(nv):
        if seen[r]: continue
        seen[r] = 1; stack = [(r, 0)]
        while stack:
            v, i = stack[-1]
            if i < len(fwd[v]):
                stack[-1] = (v, i + 1); w = fwd[v][i]
                if not seen[w]: seen[w] = 1; stack.append((w, 0))
            else:
                stack.pop(); order.append(v)
    comp = array.array('i', [-1]) * nv; sizes = []
    for r in reversed(order):
        if comp[r] >= 0: continue
        c = len(sizes); comp[r] = c; n = 0; stack = [r]
        while stack:
            v = stack.pop(); n += 1
            for w in back[v]:
                if comp[w] < 0: comp[w] = c; stack.append(w)
        sizes.append(n)
    big = max(range(len(sizes)), key=lambda c: sizes[c])
    return bytearray(1 if comp[v] == big else 0 for v in range(nv))


def main():
    global CLASSES, TILE_DEG, TILE_Q, PLACE_TYPES, MAJOR_ONLY
    args = sys.argv[1:]
    if '--major' in args:
        # National backbone: interstates, US routes and main state highways only; coarser drawing
        # tiles (the index of a 0.05° grid over the whole US would be megabytes); cities and towns.
        args.remove('--major')
        CLASSES = {k: v for k, v in CLASSES.items() if k in MAJOR}
        TILE_DEG = 0.2
        TILE_Q = 16
        PLACE_TYPES = ('city', 'town')
        MAJOR_ONLY = True
    if len(args) != 2:
        sys.exit(__doc__)
    pbf, out = args
    os.makedirs(out, exist_ok=True)
    work = os.path.join(out, '_work')
    os.makedirs(work, exist_ok=True)
    t0 = time.time()

    # ---- 1. Extract roads (with node coordinates) and places with osmium ----
    print('1. extracting roads and places with osmium')
    roads_pbf = os.path.join(work, 'roads.osm.pbf')
    roads_opl = os.path.join(work, 'roads.opl')
    places_opl = os.path.join(work, 'places.opl')
    run('osmium', 'tags-filter', '--overwrite', '-o', roads_pbf, pbf, 'w/highway=' + ','.join(CLASSES))
    run('osmium', 'add-locations-to-ways', '--overwrite', '-f', 'opl', '-o', roads_opl, roads_pbf)
    run('osmium', 'tags-filter', '--overwrite', '-f', 'opl', '-o', places_opl, pbf, 'n/place=' + ','.join(PLACE_TYPES))
    restrictions = [] if MAJOR_ONLY else read_restrictions(pbf, os.path.join(work, 'restrictions.opl'))
    restr_ways = {r[1] for r in restrictions} | {r[3] for r in restrictions}
    way_pieces = {}             # way id → [(provisional segment, first node, last node)] (restricted ways only)
    print(f'   {len(restrictions)} turn restrictions')
    delays = node_delays(roads_pbf, os.path.join(work, 'delays.opl'))
    blocked = blocking_barriers(roads_pbf, os.path.join(work, 'barriers.opl'))
    print(f'   {len(delays)} traffic lights / stop signs / signalled crossings')

    # ---- 2. Find intersections: nodes used by >1 way, plus way endpoints ----
    print('2. finding intersections')
    use = {}
    ways = 0
    for wid, tags, nodes in read_ways(roads_opl):
        if tags.get('highway') not in CLASSES or len(nodes) < 2:
            continue
        if not car_allowed(tags):
            continue
        ways += 1
        for i, (nid, _, _) in enumerate(nodes):
            c = use.get(nid, 0)
            use[nid] = c + (2 if i in (0, len(nodes) - 1) else 1)
    vertex_ids = {nid for nid, c in use.items() if c >= 2}
    # A barrier a car can't pass splits the road there; each side gets its own dead end (below).
    blocked = {nid for nid in blocked if nid in use}
    vertex_ids |= blocked
    del use
    array.array('q', sorted(blocked)).tofile(open(os.path.join(work, 'blocked_nodes.bin'), 'wb'))   # for replay_split()
    print(f'   {len(blocked)} barriers cars can\'t pass (bollards, blocks, ...)')
    print(f'   {ways} drivable ways, {len(vertex_ids)} intersections/endpoints')

    # ---- 3. Split ways into segments between intersections ----
    print('3. building segments and edges')
    vindex = {}                 # osm node id -> provisional vertex index
    vlat, vlon = [], []
    seg_class = array.array('B')
    seg_name = array.array('I')
    seg_len = array.array('f')
    seg_time = array.array('f')  # seconds, forward travel
    seg_oneway = array.array('b')  # 0 both, 1 forward only, -1 backward only
    # Waiting at traffic lights and stop signs along each piece (seconds), each way, and whether the
    # piece ends (that way) at one (then the junction delay below isn't added on top).
    seg_pen_f, seg_pen_b = array.array('f'), array.array('f')
    seg_endsig = array.array('B')   # bit 0: forward end node has a delay, bit 1: backward end node
    seg_from, seg_to = array.array('I'), array.array('I')
    seg_shape_off = array.array('I', [0])
    shape = array.array('i')   # lat/lon E6 pairs
    names, name_index = [''], {'': 0}
    max_speed = 0.0

    def vertex(nid, lat, lon):
        v = vindex.get(nid)
        if v is None:
            v = len(vlat)
            vindex[nid] = v
            vlat.append(lat)
            vlon.append(lon)
        return v

    for wid, tags, nodes in read_ways(roads_opl):
        hw = tags.get('highway')
        if hw not in CLASSES or len(nodes) < 2:
            continue
        if not car_allowed(tags):
            continue
        cls, default_mph = CLASSES[hw]
        speed = parse_speed(tags.get('maxspeed'), default_mph)
        speed = min(max(speed, 2.0), 40.0)          # ignore junk tags (2..40 m/s = 4.5..89 mph)
        max_speed = max(max_speed, speed)
        ow = tags.get('oneway', '')
        oneway = 1 if ow in ('yes', 'true', '1') else -1 if ow == '-1' else 0
        if oneway == 0 and (hw in ('motorway',) or tags.get('junction') in ('roundabout', 'circular')) and ow != 'no':
            oneway = 1
        label = tags.get('name') or tags.get('ref') or ''
        if tags.get('name') and tags.get('ref'):
            label = f"{tags['name']} ({tags['ref'].split(';')[0]})"
        nid_label = name_index.get(label)
        if nid_label is None:
            nid_label = name_index[label] = len(names)
            names.append(label)

        start = 0
        for i in range(1, len(nodes)):
            if nodes[i][0] in vertex_ids or i == len(nodes) - 1:
                piece = nodes[start:i + 1]
                length = sum(haversine(piece[k][1], piece[k][2], piece[k + 1][1], piece[k + 1][2]) for k in range(len(piece) - 1))
                # At a blocking barrier each piece ends in a vertex of its own (a negative id, not an OSM
                # node), so no route passes through it.
                a = vertex(-(len(vlat) + 1), *piece[0][1:]) if piece[0][0] in blocked else vertex(*piece[0])
                b = vertex(-(len(vlat) + 1), *piece[-1][1:]) if piece[-1][0] in blocked else vertex(*piece[-1])
                if a != b or length > 1:
                    seg_class.append(cls)
                    seg_name.append(nid_label)
                    seg_len.append(length)
                    seg_time.append(length / speed)
                    pf, ef = piece_delay(piece, delays)
                    pb, eb = piece_delay(piece[::-1], delays)
                    seg_pen_f.append(pf); seg_pen_b.append(pb); seg_endsig.append(ef | (eb << 1))
                    if wid in restr_ways:
                        way_pieces.setdefault(wid, []).append((len(seg_class) - 1, piece[0][0], piece[-1][0]))
                    seg_oneway.append(oneway)
                    seg_from.append(a)
                    seg_to.append(b)
                    for _, lat, lon in piece:
                        shape.append(round(lat * E6))
                        shape.append(round(lon * E6))
                    seg_shape_off.append(len(shape) // 2)
                start = i
    nseg = len(seg_class)
    nv = len(vlat)
    print(f'   {nseg} segments, {nv} vertices, {len(shape) // 2} shape points, {len(names)} names')

    if MAJOR_ONLY:
        # The backbone keeps only main roads, so some pieces (a stretch of state highway joined to the
        # rest only by smaller roads) can't be driven to or from the rest: a route snapped onto one
        # would find nothing. Keep the largest strongly connected part.
        keep = largest_scc(nv, seg_from, seg_to, seg_oneway)
        kept = [s_ for s_ in range(nseg) if keep[seg_from[s_]] and keep[seg_to[s_]]]
        # For scripts that replay the way splitting (build_exits.py): road piece → kept segment id or -1.
        piece_seg = array.array('i', [-1]) * nseg
        for new_s, s_ in enumerate(kept):
            piece_seg[s_] = new_s
        with open(os.path.join(work, 'piece_seg.bin'), 'wb') as f:
            piece_seg.tofile(f)
        remap = {}
        nlat, nlon = [], []
        for v in range(nv):
            if keep[v]:
                remap[v] = len(nlat); nlat.append(vlat[v]); nlon.append(vlon[v])
        vindex = {nid: remap[v] for nid, v in vindex.items() if v in remap}
        vlat, vlon = nlat, nlon
        def pick(arr, code):
            return array.array(code, (arr[s_] for s_ in kept))
        new_shape = array.array('i'); new_off = array.array('I', [0])
        for s_ in kept:
            new_shape.extend(shape[2 * seg_shape_off[s_]:2 * seg_shape_off[s_ + 1]])
            new_off.append(len(new_shape) // 2)
        seg_class, seg_name, seg_len, seg_time, seg_oneway = (pick(seg_class, 'B'), pick(seg_name, 'I'),
            pick(seg_len, 'f'), pick(seg_time, 'f'), pick(seg_oneway, 'b'))
        seg_pen_f, seg_pen_b, seg_endsig = pick(seg_pen_f, 'f'), pick(seg_pen_b, 'f'), pick(seg_endsig, 'B')
        seg_from = array.array('I', (remap[seg_from[s_]] for s_ in kept))
        seg_to = array.array('I', (remap[seg_to[s_]] for s_ in kept))
        shape, seg_shape_off = new_shape, new_off
        print(f'   largest connected part: {len(kept)} of {nseg} segments, {len(vlat)} of {nv} vertices')
        nseg = len(seg_class)
        nv = len(vlat)

    # ---- 4. Renumber vertices spatially (nearby intersections sit near each other in the file) ----
    print('4. spatial ordering')

    def hilbert(x, y, order=16):
        d, s = 0, 1 << (order - 1)
        while s > 0:
            rx = 1 if x & s else 0
            ry = 1 if y & s else 0
            d += s * s * ((3 * rx) ^ ry)
            if ry == 0:
                if rx == 1:
                    x, y = s - 1 - x, s - 1 - y
                x, y = y, x
            s >>= 1
        return d

    minlat, maxlat, minlon, maxlon = min(vlat), max(vlat), min(vlon), max(vlon)
    scale = 65535 / max(maxlat - minlat, maxlon - minlon)
    order = sorted(range(nv), key=lambda v: hilbert(int((vlon[v] - minlon) * scale), int((vlat[v] - minlat) * scale)))
    newid = array.array('I', bytes(4 * nv))
    for new, old in enumerate(order):
        newid[old] = new

    # ---- 5. Directed edges in CSR form (forward adjacency) ----
    print('5. directed edges')
    out_edges = [[] for _ in range(nv)]
    # Travel time = length at the road's speed + waiting at lights / stop signs on the way + a few
    # seconds at each town junction (cars turning, pulling out, crossing). Without these, a route
    # through downtown at the posted 25-35 mph looked quicker than the bypass (Lexington, 2026-12-09:
    # 45 min expected, 78 driven).
    deg = array.array('H', bytes(2 * nv))
    for s in range(nseg):
        deg[seg_from[s]] = min(65535, deg[seg_from[s]] + 1); deg[seg_to[s]] = min(65535, deg[seg_to[s]] + 1)
    def junction(s, end_vertex, end_has_delay):
        c = seg_class[s]
        return JUNCTION_S if c >= 4 and c not in (5, 7, 9) and deg[end_vertex] >= 3 and not end_has_delay else 0
    for s in range(nseg):
        a, b = newid[seg_from[s]], newid[seg_to[s]]
        tf = seg_time[s] + seg_pen_f[s] + junction(s, seg_to[s], seg_endsig[s] & 1)
        tb = seg_time[s] + seg_pen_b[s] + junction(s, seg_from[s], seg_endsig[s] & 2)
        if seg_oneway[s] >= 0:
            out_edges[a].append((b, max(1, round(tf * 10)), s, 0))       # tenths of a second
        if seg_oneway[s] <= 0:
            out_edges[b].append((a, max(1, round(tb * 10)), s, 1))
    offsets = array.array('I', [0])
    e_target, e_time, e_seg = array.array('I'), array.array('I'), array.array('I')
    for v in range(nv):
        for (b, t, s, rev) in out_edges[v]:
            e_target.append(b)
            e_time.append(t)
            e_seg.append(s | (rev << 31))       # high bit: travelled against the segment's shape order
        offsets.append(len(e_target))
    del out_edges
    ne = len(e_target)
    write_turns(out, restrictions, way_pieces, vindex, newid, offsets, e_seg)
    lat_e6 = array.array('i', (round(vlat[old] * E6) for old in order))
    lon_e6 = array.array('i', (round(vlon[old] * E6) for old in order))
    print(f'   {ne} directed edges')
    # OSM node id of every vertex (build-side only: joins packs to the backbone).
    nid_of = array.array('q', bytes(8 * nv))
    for nid, v in vindex.items():
        nid_of[newid[v]] = nid
    with open(os.path.join(out, 'nodeids.bin'), 'wb') as f:
        nid_of.tofile(f)
    del nid_of

    # ---- 6. Write graph.bin, segments.bin, names.bin ----
    print('6. writing files')
    with open(os.path.join(out, 'graph.bin'), 'wb') as f:
        f.write(struct.pack('<4sIII', MAGIC['graph'], VERSION, nv, ne))
        for arr in (lat_e6, lon_e6, offsets, e_target, e_time, e_seg):
            arr.tofile(f)

    seg_from_new = array.array('I', (newid[x] for x in seg_from))
    seg_to_new = array.array('I', (newid[x] for x in seg_to))
    with open(os.path.join(out, 'segments.bin'), 'wb') as f:
        f.write(struct.pack('<4sIII', MAGIC['seg'], VERSION, nseg, len(shape) // 2))
        for arr in (seg_class, ):
            arr.tofile(f)
        f.write(b'\0' * ((4 - nseg % 4) % 4))     # align following uint32 arrays
        for arr in (seg_name, seg_len, seg_from_new, seg_to_new, seg_shape_off, shape):
            arr.tofile(f)

    blob = bytearray()
    name_off = array.array('I', [0])
    for n in names:
        blob += n.encode('utf-8')
        name_off.append(len(blob))
    with open(os.path.join(out, 'names.bin'), 'wb') as f:
        f.write(struct.pack('<4sII', MAGIC['names'], VERSION, len(names)))
        name_off.tofile(f)
        f.write(blob)

    # ---- 7. Display tiles: for each grid cell, the runs of road shape inside it ----
    # A run = consecutive shape points inside the cell plus one point either side, so lines reach the edge.
    # Points are int16 offsets from the cell's SW corner in units of q microdegrees (q=4 → ±0.13°).
    print('7. display tiles')
    tlat0 = math.floor(minlat / TILE_DEG) * TILE_DEG
    tlon0 = math.floor(minlon / TILE_DEG) * TILE_DEG
    rows = int(math.ceil((maxlat - tlat0) / TILE_DEG)) + 1
    cols = int(math.ceil((maxlon - tlon0) / TILE_DEG)) + 1
    q = TILE_Q
    cell_of = lambda la, lo: (int((la - tlat0) / TILE_DEG), int((lo - tlon0) / TILE_DEG))
    buckets = {}
    for s_ in range(nseg):
        a, b = seg_shape_off[s_], seg_shape_off[s_ + 1]
        cells = [cell_of(shape[2 * p] / E6, shape[2 * p + 1] / E6) for p in range(a, b)]
        for c in set(cells):
            i, n = 0, b - a
            while i < n:
                if cells[i] != c:
                    i += 1
                    continue
                j = i
                while j + 1 < n and cells[j + 1] == c:
                    j += 1
                lo_i, hi_i = max(0, i - 1), min(n - 1, j + 1)
                buckets.setdefault(c, []).append((s_, a + lo_i, a + hi_i + 1))
                i = j + 1
    # Tile record: uint32 run count, then per run: uint32 seg id, uint8 class, uint8 pad, uint16 npoints,
    # npoints x (int16 dlat, int16 dlon).
    idx = array.array('I', bytes(8 * rows * cols))     # (offset, length) per cell
    clamped = 0
    with open(os.path.join(out, 'tiles.bin'), 'wb') as f:
        f.write(struct.pack('<4sIIIdddI', MAGIC['tiles'], VERSION, rows, cols, tlat0, tlon0, TILE_DEG, q))
        pos = f.tell()
        for (r, c), runs in sorted(buckets.items()):
            if not (0 <= r < rows and 0 <= c < cols):
                continue
            base_lat = round((tlat0 + r * TILE_DEG) * E6)
            base_lon = round((tlon0 + c * TILE_DEG) * E6)
            rec = bytearray(struct.pack('<I', len(runs)))
            for (sid, pa, pb) in sorted(runs, key=lambda x: -seg_class[x[0]]):   # minor roads first, majors drawn on top
                rec += struct.pack('<IBBH', sid, seg_class[sid], 0, pb - pa)
                for p in range(pa, pb):
                    dl = (shape[2 * p] - base_lat) // q
                    do = (shape[2 * p + 1] - base_lon) // q
                    if not (-32768 <= dl <= 32767 and -32768 <= do <= 32767):
                        clamped += 1
                    rec += struct.pack('<hh', max(-32768, min(32767, dl)), max(-32768, min(32767, do)))
            f.write(rec)
            k = r * cols + c
            idx[2 * k], idx[2 * k + 1] = pos, len(rec)
            pos += len(rec)
    with open(os.path.join(out, 'tiles.idx'), 'wb') as f:
        idx.tofile(f)
    print(f'   {len(buckets)} non-empty cells of {rows}x{cols}; {clamped} points clamped')

    # ---- 8. Places, snapped to the nearest intersection ----
    print('8. places')
    grid = {}
    for v in range(nv):
        grid.setdefault((lat_e6[v] // 20000, lon_e6[v] // 20000), []).append(v)
    places = []
    with open(places_opl, encoding='utf-8') as f:
        for line in f:
            if not line.startswith('n'):
                continue
            parts = line.rstrip('\n').split(' ')
            tags, lat, lon = {}, None, None
            for p in parts[1:]:
                if p.startswith('T'):
                    tags = parse_tags(p[1:])
                elif p.startswith('x') and len(p) > 1:
                    lon = float(p[1:])
                elif p.startswith('y') and len(p) > 1:
                    lat = float(p[1:])
            if lat is None or not tags.get('name') or tags.get('place') not in PLACE_TYPES:
                continue
            gy, gx = round(lat * E6) // 20000, round(lon * E6) // 20000
            best, bestd = None, 1e18
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for v in grid.get((gy + dy, gx + dx), ()):
                        d = (lat_e6[v] / E6 - lat) ** 2 + ((lon_e6[v] / E6 - lon) * 0.79) ** 2
                        if d < bestd:
                            best, bestd = v, d
            if best is None:
                continue
            try:
                pop = int(tags.get('population', '0').replace(',', ''))
            except ValueError:
                pop = 0
            places.append({'n': tags['name'], 't': tags['place'], 'lat': round(lat, 5), 'lon': round(lon, 5),
                           'v': best, 'p': pop, 'c': tags.get('is_in:county') or tags.get('addr:county') or ''})
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from place_states import add_states          # 's': "KY", from the Census state boundaries
    add_states(places)
    # A state map also gets its state's towns that OSM has no place node for (Fort Knox, KY is only
    # a military area there), from the Census place list; routed to by position (no v).
    from census_places import missing, STATE_OF_REGION
    region = os.path.basename(os.path.normpath(out))
    if places and region in STATE_OF_REGION:
        places += missing(places, {STATE_OF_REGION[region]})
    rank = {t: i for i, t in enumerate(PLACE_TYPES)}
    places.sort(key=lambda p: (rank[p['t']], -p['p'], p['n']))
    with open(os.path.join(out, 'places.json'), 'w', encoding='utf-8') as f:
        json.dump(places, f, separators=(',', ':'), ensure_ascii=False)

    meta = {
        'version': VERSION, 'region': os.path.basename(out), 'built': time.strftime('%Y-%m-%d'),
        'source': os.path.basename(pbf), 'attribution': '© OpenStreetMap contributors (ODbL)',
        'vertices': nv, 'edges': ne, 'segments': nseg, 'shape_points': len(shape) // 2, 'names': len(names),
        'places': len(places), 'bounds': [minlat, minlon, maxlat, maxlon],
        'tiles': {'rows': rows, 'cols': cols, 'lat0': tlat0, 'lon0': tlon0, 'deg': TILE_DEG, 'q': q},
        'classes': {k: v[0] for k, v in CLASSES.items()},
        'max_speed_mps': max_speed,
    }
    with open(os.path.join(out, 'meta.json'), 'w') as f:
        json.dump(meta, f, indent=1)
    sizes = {n: os.path.getsize(os.path.join(out, n)) for n in os.listdir(out) if not n.startswith('_')}
    for n, sz in sorted(sizes.items()):
        print(f'   {n:14s} {sz / 1e6:8.1f} MB')
    print(f'done in {time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
