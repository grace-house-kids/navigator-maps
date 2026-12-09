#!/usr/bin/env python3
"""Phone files for the backbone's contraction hierarchy (from ch.c's ch_edges.bin).

    python3 -I build/ch/build_ch_pages.py out/backbone

Vertex order for the phone ("CH ids"): the most important 5% by CH rank first (they appear in most
long routes, so their few blocks stay cached), then the rest; each part in the backbone's Hilbert
order. Measured on an 8-state test backbone: ~5.5 blocks read per route instead of ~47.

chp.bin:     '<4sIIIIII' NAVX, version 1, nv, nblocks, shift (12), ncore, 0
             u32 blockByte[nblocks+1]
             per block (n vertices): u32 orig[n] (backbone vertex id), u32 outOff[n+1], u32 inOff[n+1],
               then up-out entries (to higher rank: u32 neighbour CH id, u32 weight 0.1 s, u32 CH edge),
               then up-in entries (from higher rank, same layout)
chedges.bin: '<4sIII' NAVE, version 1, nedges, 0; per CH edge: u32 from, u32 to (backbone vertex ids),
             u32 weight, i32 a, i32 b  (b = -1: a = backbone graph edge id; else a, b = child CH edges)
chid.bin:    u32 CH id of each backbone vertex (build side, and for packs' portal tables)
"""
import array
import os
import struct
import sys

SHIFT = 12


def main():
    out = sys.argv[1]
    raw = open(os.path.join(out, 'ch_edges.bin'), 'rb').read()
    magic, ver, nv, ne = struct.unpack_from('<4sIII', raw, 0)
    rank = array.array('I'); rank.frombytes(raw[16:16 + 4 * nv])
    edges = raw[16 + 4 * nv:]
    assert len(edges) == 20 * ne
    ncore = (nv + 19) // 20
    core = set(sorted(range(nv), key=lambda v: -rank[v])[:ncore])
    order = [v for v in range(nv) if v in core] + [v for v in range(nv) if v not in core]
    chid = array.array('I', bytes(4 * nv))
    for i, v in enumerate(order):
        chid[v] = i
    # Up graphs, keeping the lightest of parallel edges.
    up_out = [dict() for _ in range(nv)]; up_in = [dict() for _ in range(nv)]
    E = struct.Struct('<IIIii')
    for i in range(ne):
        f, t, w, a, b = E.unpack_from(edges, 20 * i)
        if f == t:
            continue
        if rank[t] > rank[f]:
            cur = up_out[f].get(t)
            if cur is None or w < cur[0]:
                up_out[f][t] = (w, i)
        else:
            cur = up_in[t].get(f)
            if cur is None or w < cur[0]:
                up_in[t][f] = (w, i)
    size = 1 << SHIFT
    nblocks = (nv + size - 1) // size
    blobs = []
    for b in range(nblocks):
        ids = order[b * size:(b + 1) * size]
        orig = array.array('I', ids)
        oo = array.array('I', [0]); io = array.array('I', [0]); ent_o = array.array('I'); ent_i = array.array('I')
        for v in ids:
            for t, (w, e) in up_out[v].items():
                ent_o.extend((chid[t], w, e))
            oo.append(len(ent_o) // 3)
        for v in ids:
            for f, (w, e) in up_in[v].items():
                ent_i.extend((chid[f], w, e))
            io.append(len(ent_i) // 3)
        blobs.append(orig.tobytes() + oo.tobytes() + io.tobytes() + ent_o.tobytes() + ent_i.tobytes())
    head = 28 + 4 * (nblocks + 1)
    pos = head; bb = array.array('I')
    for bl in blobs:
        bb.append(pos); pos += len(bl)
    bb.append(pos)
    with open(os.path.join(out, 'chp.bin'), 'wb') as f:
        f.write(struct.pack('<4sIIIIII', b'NAVX', 1, nv, nblocks, SHIFT, ncore, 0))
        bb.tofile(f)
        for bl in blobs:
            f.write(bl)
    with open(os.path.join(out, 'chedges.bin'), 'wb') as f:
        f.write(struct.pack('<4sIII', b'NAVE', 1, ne, 0))
        f.write(edges)
    with open(os.path.join(out, 'chid.bin'), 'wb') as f:
        chid.tofile(f)
    print(f'chp.bin: {nblocks} blocks ({(ncore + size - 1) // size} core), {pos / 1e6:.1f} MB; '
          f'chedges.bin {os.path.getsize(os.path.join(out, "chedges.bin")) / 1e6:.1f} MB')


if __name__ == '__main__':
    main()
