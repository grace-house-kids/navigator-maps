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
"""
import array
import os
import struct
import sys

SHIFT = 12


def main():
    out = sys.argv[1]
    with open(os.path.join(out, 'graph.bin'), 'rb') as f:
        _, _, nv, ne = struct.unpack('<4sIII', f.read(16))
        def take(code, n):
            a = array.array(code); a.fromfile(f, n); return a
        lat = take('i', nv); lon = take('i', nv); off = take('I', nv + 1)
        target = take('I', ne); time_ = take('I', ne); eseg = take('I', ne)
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
        blob = b''.join(p.tobytes() for p in parts)
        block_byte.append(pos); block_edge.append(e0)
        blobs.append(blob); pos += len(blob)
    block_byte.append(pos); block_edge.append(ne)
    with open(os.path.join(out, 'graphp.bin'), 'wb') as f:
        f.write(struct.pack('<4sIIIIII', b'NAVQ', 1, nv, ne, SHIFT, nblocks, 0))
        block_byte.tofile(f); block_edge.tofile(f)
        for blob in blobs:
            f.write(blob)
    print(f'graphp.bin: {nblocks} blocks of {size} vertices, {pos / 1e6:.1f} MB '
          f'(largest block {max(len(b) for b in blobs) / 1e3:.0f} KB)')


if __name__ == '__main__':
    main()
