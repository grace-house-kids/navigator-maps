"""Read US Census TIGER/Line ADDRFEAT shapefiles (address ranges along road edges) straight from
the county .zip files. Pure Python: dBase III + shapefile PolyLine readers."""
import struct
import zipfile


def read_dbf(data):
    n, hlen, rlen = struct.unpack('<xxxxIHH', data[:12])
    fields, o = [], 32
    while data[o] != 0x0D:
        name = data[o:o + 11].split(b'\0')[0].decode('ascii')
        flen = data[o + 16]
        fields.append((name, flen))
        o += 32
    rows = []
    for i in range(n):
        r = hlen + i * rlen + 1         # skip deletion flag
        row = {}
        for name, flen in fields:
            row[name] = data[r:r + flen].decode('utf-8', 'replace').strip()
            r += flen
        rows.append(row)
    return rows


def read_shp(data):
    """PolyLine records → list of [(lon, lat), ...] (parts joined)."""
    out, o = [], 100
    while o + 8 <= len(data):
        _, clen = struct.unpack('>II', data[o:o + 8])
        rec = data[o + 8:o + 8 + clen * 2]
        o += 8 + clen * 2
        stype = struct.unpack('<i', rec[:4])[0]
        if stype == 0:
            out.append([])
            continue
        nparts, npts = struct.unpack('<ii', rec[36:44])
        p0 = 44 + 4 * nparts
        xy = struct.unpack(f'<{2 * npts}d', rec[p0:p0 + 16 * npts])
        out.append([(xy[2 * i], xy[2 * i + 1]) for i in range(npts)])
    return out


def read_county(path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        dbf = z.read(next(n for n in names if n.endswith('.dbf')))
        shp = z.read(next(n for n in names if n.endswith('.shp')))
    rows = read_dbf(dbf)
    shapes = read_shp(shp)
    assert len(rows) == len(shapes), path
    return list(zip(rows, shapes))
