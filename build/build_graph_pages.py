#!/usr/bin/env python3
"""graph.bin → graphp.bin: the routing graph in blocks the phone loads only when the route search
reaches them (the whole graph doesn't fit in the phone's memory once neighbouring states are in).

    python3 -I build/build_graph_pages.py out/kentucky

Vertices are already in Hilbert order (build_data.py), so a block of 4096 consecutive vertices is a
compact patch of map. Each block holds its vertices and all their outgoing edges, with the target's
coordinates copied into the edge so the search can estimate distances without loading the target's
block.

graphp.bin:
  '<4sIIIIII' NAVQ, version 1, nv, ne, block_shift, nblocks, 0          (28 bytes)
  u32 blockByte[nblocks+1]   byte offset of each block in the file
  u32 blockEdge[nblocks+1]   global index of each block's first edge
  per block (n vertices, m edges):
    i32 lat[n], i32 lon[n]           microdegrees
    u32 off[n+1]                     edges of vertex v0+i: off[i]..off[i+1] (block-local)
    u32 target[m], u32 time[m]       target vertex, travel time (0.1 s)
    u32 eseg[m]                      segment id | reversed << 31
    i32 tlat[m], i32 tlon[m]         target's coordinates
    u8 bin[m], u8 bout[m]            (version 2) direction of travel arriving at the target / leaving
                                     the source, over the last / first ~20 m of road (256 = 360°,
                                     clockwise from north): turn costs in the route search
"""
import array
import math
import os
import struct
import sys

SHIFT = 12
LOOK_M = 20


def seg_bearings(out, nseg_expected=None):
    """Per segment (shape order): (direction leaving its first point, direction arriving at its last),
    as bytes 0..255."""
    with open(os.path.join(out, 'segments.bin'), 'rb') as f:
        _, _, nseg, npts = struct.unpack('<4sIII', f.read(16))
        f.read(nseg + (4 - nseg % 4) % 4 + nseg * 16)
        so = array.array('I'); so.fromfile(f, nseg + 1)
        pts = array.array('i'); pts.fromfile(f, 2 * npts)
    def brg(la1, lo1, la2, lo2):
        k = math.cos(la1 * 1e-6 * math.pi / 180)
        return math.atan2((lo2 - lo1) * k, la2 - la1)
    def q(rad):
        return int(round((math.degrees(rad) % 360) / 360 * 256)) & 255
    dep = bytearray(nseg); arr = bytearray(nseg)
    for s_ in range(nseg):
        a, b = so[s_], so[s_ + 1]
        la0, lo0 = pts[2 * a], pts[2 * a + 1]
        d = 0.0; j = a + 1
        while j < b - 1:
            d += math.hypot((pts[2 * j] - pts[2 * j - 2]) * 0.11054, (pts[2 * j + 1] - pts[2 * j - 1]) * 0.0885)
            if d >= LOOK_M: break
            j += 1
        dep[s_] = q(brg(la0, lo0, pts[2 * j], pts[2 * j + 1])) if b - a >= 2 else 0
        la1, lo1 = pts[2 * (b - 1)], pts[2 * (b - 1) + 1]
        d = 0.0; j = b - 2
        while j > a:
            d += math.hypot((pts[2 * j] - pts[2 * j + 2]) * 0.11054, (pts[2 * j + 1] - pts[2 * j + 3]) * 0.0885)
            if d >= LOOK_M: break
            j -= 1
        arr[s_] = q(brg(pts[2 * j], pts[2 * j + 1], la1, lo1)) if b - a >= 2 else 0
    return dep, arr


def main():
    out = sys.argv[1]
    with open(os.path.join(out, 'graph.bin'), 'rb') as f:
        _, _, nv, ne = struct.unpack('<4sIII', f.read(16))
        def take(code, n):
            a = array.array(code); a.fromfile(f, n); return a
        lat = take('i', nv); lon = take('i', nv); off = take('I', nv + 1)
        target = take('I', ne); time_ = take('I', ne); eseg = take('I', ne)
    dep, arrv = seg_bearings(out)
    # Per edge: travelling the segment forward, leave along dep and arrive along arr; backward, the
    # reverse of each.
    bin_ = bytearray(ne); bout = bytearray(ne)
    for e in range(ne):
        s_ = eseg[e] & 0x7fffffff
        if eseg[e] >> 31:
            bout[e] = (arrv[s_] + 128) & 255; bin_[e] = (dep[s_] + 128) & 255
        else:
            bout[e] = dep[s_]; bin_[e] = arrv[s_]
    size = 1 << SHIFT
    nblocks = (nv + size - 1) // size
    header = 28 + 8 * (nblocks + 1)
    block_byte = array.array('I'); block_edge = array.array('I')
    blobs = []
    pos = header
    for b in range(nblocks):
        v0, v1 = b * size, min(nv, (b + 1) * size)
        e0, e1 = off[v0], off[v1]
        tgt = target[e0:e1]
        parts = [lat[v0:v1], lon[v0:v1], array.array('I', (off[v] - e0 for v in range(v0, v1 + 1))),
                 tgt, time_[e0:e1], eseg[e0:e1],
                 array.array('i', (lat[t] for t in tgt)), array.array('i', (lon[t] for t in tgt))]
        blob = b''.join(p.tobytes() for p in parts) + bytes(bin_[e0:e1]) + bytes(bout[e0:e1])
        block_byte.append(pos); block_edge.append(e0)
        blobs.append(blob); pos += len(blob)
    block_byte.append(pos); block_edge.append(ne)
    with open(os.path.join(out, 'graphp.bin'), 'wb') as f:
        f.write(struct.pack('<4sIIIIII', b'NAVQ', 2, nv, ne, SHIFT, nblocks, 0))
        block_byte.tofile(f); block_edge.tofile(f)
        for blob in blobs:
            f.write(blob)
    print(f'graphp.bin: {nblocks} blocks of {size} vertices, {pos / 1e6:.1f} MB '
          f'(largest block {max(len(b) for b in blobs) / 1e3:.0f} KB)')


if __name__ == '__main__':
    main()
