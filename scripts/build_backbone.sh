#!/bin/sh
# National backbone for Navigator: interstates, US routes and main state highways for all 50 states
# + DC, with a contraction hierarchy. One state at a time (keeps disk use small on the runner).
# Needs: python3, osmium-tool, cc. Output: out/backbone/ (graph.bin, segments.bin, names.bin,
# nodeids.bin, ch_edges.bin, ...).
set -e
cd "$(dirname "$0")/.."
SRC=sources/backbone
OUT=out/backbone
mkdir -p "$SRC" "$OUT"
STATES="alabama alaska arizona arkansas california colorado connecticut delaware district-of-columbia florida georgia hawaii idaho illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada new-hampshire new-jersey new-mexico new-york north-carolina north-dakota ohio oklahoma oregon pennsylvania rhode-island south-carolina south-dakota tennessee texas utah vermont virginia washington west-virginia wisconsin wyoming"
for s in $STATES; do
  if [ ! -s "$SRC/$s-major.osm.pbf" ]; then
    for try in 1 2 3 4 5; do
      curl -4 -sSfL --retry 3 -A "navigator-maps-build" -o "$SRC/$s.osm.pbf" "https://download.geofabrik.de/north-america/us/$s-latest.osm.pbf" && break
      sleep $((try * 30))
    done
    osmium tags-filter -O -o "$SRC/$s-major.osm.pbf" "$SRC/$s.osm.pbf" w/highway=motorway,motorway_link,trunk,trunk_link,primary,primary_link
    rm -f "$SRC/$s.osm.pbf"
    echo "$s: $(du -h "$SRC/$s-major.osm.pbf" | cut -f1)"
  fi
done
osmium merge -O -o "$SRC/major.osh.pbf" "$SRC"/*-major.osm.pbf
osmium time-filter -O -o "$SRC/major.osm.pbf" "$SRC/major.osh.pbf"
rm -f "$SRC/major.osh.pbf"
python3 -I build/build_data.py --major "$SRC/major.osm.pbf" "$OUT"
cc -O2 -o build/ch/ch build/ch/ch.c
build/ch/ch "$OUT/graph.bin" "$OUT/ch_edges.bin"
ls -l "$OUT"
