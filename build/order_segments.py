#!/usr/bin/env python3
"""Renumber road segments by location (Hilbert order of each segment's middle point) and rewrite every
file that refers to them: segp.bin, shapes.bin, graphp.bin (edge → segment), tiles.bin (run → segment)
lanes.bin and exits.bin. Run after build_seg_pages.py and build_graph_pages.py.

    python3 -I build/order_segments.py out/kentucky

Why: the phone reads segment records a block of 4096 at a time. In OSM-file order a route's segments
are scattered over hundreds of blocks (Nashville → Cincinnati: 281 block reads, 7.6 s); in map order
they sit in a few neighbouring blocks. Vertices are already in Hilbert order (build_data.py).
"""
import array
import json
import os
import struct
import sys

REC = 24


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


def main():
    out = sys.argv[1]
    p = lambda n: os.path.join(out, n)
    seg = open(p('segp.bin'), 'rb').read()
    nseg = struct.unpack_from('<I', seg, 8)[0]
    offs = [struct.unpack_from('<I', seg, 16 + i * REC + 20)[0] for i in range(nseg)]
    offs.append(struct.unpack_from('<I', seg, 16 + nseg * REC)[0])
    shapes = array.array('i')
    with open(p('shapes.bin'), 'rb') as f:
        hdr = f.read(16)
        shapes.fromfile(f, offs[-1] * 2)

    # Hilbert key of each segment's middle point.
    lats = shapes[0::2]; lons = shapes[1::2]
    minlat, maxlat, minlon, maxlon = min(lats), max(lats), min(lons), max(lons)
    del lats, lons
    scale = 65535 / max(maxlat - minlat, maxlon - minlon)
    keys = []
    for s in range(nseg):
        m = (offs[s] + offs[s + 1] - 1) // 2
        keys.append(hilbert(int((shapes[2 * m + 1] - minlon) * scale), int((shapes[2 * m] - minlat) * scale)))
    order = sorted(range(nseg), key=keys.__getitem__)          # new id → old id
    del keys
    new_of = array.array('I', bytes(4 * nseg))
    for new, old in enumerate(order):
        new_of[old] = new
    moved = sum(1 for new, old in enumerate(order) if new != old)
    if not moved:
        print('segments already in map order'); return

    # segp.bin + shapes.bin in the new order.
    out_seg = bytearray(seg[:16])
    out_shapes = array.array('i')
    for old in order:
        rec = bytearray(seg[16 + old * REC:16 + (old + 1) * REC])
        struct.pack_into('<I', rec, 20, len(out_shapes) // 2)
        out_seg += rec
        out_shapes.extend(shapes[2 * offs[old]:2 * offs[old + 1]])
    out_seg += struct.pack('<I', len(out_shapes) // 2)
    with open(p('segp.bin'), 'wb') as f:
        f.write(out_seg)
    with open(p('shapes.bin'), 'wb') as f:
        f.write(hdr); out_shapes.tofile(f)
    del out_shapes, shapes

    # graphp.bin: eseg arrays inside each block (segment | reversed << 31).
    g = bytearray(open(p('graphp.bin'), 'rb').read())
    _, _, nv, ne, shift, nblocks, _ = struct.unpack_from('<4sIIIIII', g, 0)
    bbyte = struct.unpack_from(f'<{nblocks + 1}I', g, 28)
    bedge = struct.unpack_from(f'<{nblocks + 1}I', g, 28 + 4 * (nblocks + 1))
    for b in range(nblocks):
        n = min(nv, (b + 1) << shift) - (b << shift); m = bedge[b + 1] - bedge[b]
        at = bbyte[b] + 4 * (2 * n + (n + 1) + 2 * m)            # lat, lon, off, target, time → eseg
        es = array.array('I'); es.frombytes(bytes(g[at:at + 4 * m]))
        for i in range(m):
            es[i] = new_of[es[i] & 0x7fffffff] | (es[i] & 0x80000000)
        g[at:at + 4 * m] = es.tobytes()
    open(p('graphp.bin'), 'wb').write(g)
    del g

    # tiles.bin: each run starts with u32 segment id.
    meta = json.load(open(p('meta.json')))
    idx = array.array('I'); idx.frombytes(open(p('tiles.idx'), 'rb').read())
    t = bytearray(open(p('tiles.bin'), 'rb').read())
    for cell in range(len(idx) // 2):
        o, ln = idx[2 * cell], idx[2 * cell + 1]
        if not ln:
            continue
        count = struct.unpack_from('<I', t, o)[0]; q = o + 4
        for _ in range(count):
            sid, _, _, npts = struct.unpack_from('<IBBH', t, q)
            struct.pack_into('<I', t, q, new_of[sid])
            q += 8 + 4 * npts
    open(p('tiles.bin'), 'wb').write(t)
    del t

    # lanes.bin, exits.bin: sparse, sorted by segment.
    for lp in (p('lanes.bin'), p('exits.bin')):
        if not os.path.exists(lp):
            continue
        lb = open(lp, 'rb').read()
        magic, ver, n = struct.unpack_from('<4sII', lb, 0)
        segs = struct.unpack_from(f'<{n}I', lb, 12); fw = struct.unpack_from(f'<{n}H', lb, 12 + 4 * n)
        bk = struct.unpack_from(f'<{n}H', lb, 12 + 6 * n)
        rows = sorted((new_of[s], a, c) for s, a, c in zip(segs, fw, bk))
        with open(lp, 'wb') as f:
            f.write(struct.pack('<4sII', magic, ver, n))
            array.array('I', [r[0] for r in rows]).tofile(f)
            array.array('H', [r[1] for r in rows]).tofile(f)
            array.array('H', [r[2] for r in rows]).tofile(f)
    meta['segments_order'] = 'hilbert'
    json.dump(meta, open(p('meta.json'), 'w'), indent=1)
    print(f'renumbered {moved:,} of {nseg:,} segments into map order')


if __name__ == '__main__':
    main()
