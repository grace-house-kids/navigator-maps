#!/usr/bin/env python3
"""segments.bin (+ speeds.bin) → segp.bin + shapes.bin: per-segment details as fixed-size records the
phone reads a block at a time, instead of whole arrays in RAM (~21 bytes per segment: 30 MB for the
Kentucky region, ~1.5 GB for the US).

    python3 -I build/build_seg_pages.py out/kentucky

segp.bin:   '<4sIII' NAVR, version 1, segments, 0; then per segment (24 bytes):
              u8 class, u8 speed limit mph (0 = unknown), u16 0, u32 name id, f32 length m,
              u32 from vertex, u32 to vertex, u32 first shape point
            then one more u32: total shape points (so segment s's points are off[s] .. off[s+1])
shapes.bin: '<4sIII' NAVS, version 2, 0, points; then i32 lat, lon (microdegrees) per point
"""
import array
import os
import struct
import sys

REC = struct.Struct('<BBHIfIII')


def main():
    out = sys.argv[1]
    with open(os.path.join(out, 'segments.bin'), 'rb') as f:
        _, _, nseg, npts = struct.unpack('<4sIII', f.read(16))
        cls = f.read(nseg); f.read((4 - nseg % 4) % 4)
        def take(code, n):
            a = array.array(code); a.fromfile(f, n); return a
        name = take('I', nseg); length = take('f', nseg); frm = take('I', nseg); to = take('I', nseg)
        off = take('I', nseg + 1)
        shape_start = f.tell()
    speeds = bytes(nseg)
    sp = os.path.join(out, 'speeds.bin')
    if os.path.exists(sp):
        with open(sp, 'rb') as f:
            _, _, n = struct.unpack('<4sII', f.read(12))
            if n == nseg:
                speeds = f.read(nseg)
    with open(os.path.join(out, 'segp.bin'), 'wb') as f:
        f.write(struct.pack('<4sIII', b'NAVR', 1, nseg, 0))
        buf = bytearray(REC.size * nseg)
        for s in range(nseg):
            REC.pack_into(buf, s * REC.size, cls[s], speeds[s], 0, name[s], length[s], frm[s], to[s], off[s])
        f.write(buf)
        f.write(struct.pack('<I', off[nseg]))
    with open(os.path.join(out, 'segments.bin'), 'rb') as src, open(os.path.join(out, 'shapes.bin'), 'wb') as dst:
        dst.write(struct.pack('<4sIII', b'NAVS', 2, 0, npts))
        src.seek(shape_start)
        while True:
            chunk = src.read(1 << 22)
            if not chunk:
                break
            dst.write(chunk)
    print(f'segp.bin: {nseg:,} records ({os.path.getsize(os.path.join(out, "segp.bin")) / 1e6:.1f} MB), '
          f'shapes.bin: {npts:,} points ({os.path.getsize(os.path.join(out, "shapes.bin")) / 1e6:.1f} MB)')


if __name__ == '__main__':
    main()
