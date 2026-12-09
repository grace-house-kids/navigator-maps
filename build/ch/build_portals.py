#!/usr/bin/env python3
"""Portals: where a detailed map pack meets the national backbone.

    python3 -I build/ch/build_portals.py out/region out/backbone

A portal is a pack intersection that is also a backbone intersection (the same OSM node: matched by
its exact coordinates, which both builds take from OSM). Long routes run from the start through the
pack to a portal, across the backbone's shortcut layer, and on to the destination.

portals.bin (in the pack folder):
  '<4sIII' NAVP, version 1, n, backbone vertex count (to spot a pack paired with another backbone)
  u32 packV[n]   sorted
  u32 chId[n]    the backbone vertex's id in the shortcut layer (chid.bin)
  u32 bbV[n]     the backbone vertex itself
"""
import array
import os
import struct
import sys


def coords(folder):
    """Vertex coordinates from graph.bin, or from the phone's paged graphp.bin when that's all there is."""
    path = os.path.join(folder, 'graph.bin')
    if os.path.exists(path):
        with open(path, 'rb') as f:
            _, _, nv, ne = struct.unpack('<4sIII', f.read(16))
            lat = array.array('i'); lat.fromfile(f, nv)
            lon = array.array('i'); lon.fromfile(f, nv)
        return nv, lat, lon
    raw = open(os.path.join(folder, 'graphp.bin'), 'rb').read()
    _, _, nv, ne, shift, nblocks, _ = struct.unpack_from('<4sIIIIII', raw, 0)
    block_byte = struct.unpack_from(f'<{nblocks + 1}I', raw, 28)
    lat = array.array('i'); lon = array.array('i')
    for b in range(nblocks):
        n = min(nv, (b + 1) << shift) - (b << shift)
        o = block_byte[b]
        lat.frombytes(raw[o:o + 4 * n]); lon.frombytes(raw[o + 4 * n:o + 8 * n])
    return nv, lat, lon


def main():
    pack, bb = sys.argv[1], sys.argv[2]
    pnv, plat, plon = coords(pack)
    bnv, blat, blon = coords(bb)
    chid = array.array('I'); chid.frombytes(open(os.path.join(bb, 'chid.bin'), 'rb').read())
    assert len(chid) == bnv, 'chid.bin does not match the backbone graph'
    where = {}
    for v in range(bnv):
        where[(blat[v], blon[v])] = v
    pv = []; cv = []; bv = []
    for v in range(pnv):
        b = where.get((plat[v], plon[v]))
        if b is not None:
            pv.append(v); cv.append(chid[b]); bv.append(b)
    with open(os.path.join(pack, 'portals.bin'), 'wb') as f:
        f.write(struct.pack('<4sIII', b'NAVP', 1, len(pv), bnv))
        array.array('I', pv).tofile(f)
        array.array('I', cv).tofile(f)
        array.array('I', bv).tofile(f)
    print(f'portals: {len(pv)} of {pnv} pack intersections are backbone intersections ({bnv} in the backbone)')


if __name__ == '__main__':
    main()
