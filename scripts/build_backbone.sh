#!/bin/sh
# National backbone for Navigator: interstates, US routes and main state highways of the 48 joined
# states + DC (Alaska and Hawaii have no road link to them), with a contraction hierarchy, plus cities
# and towns for search. One state at a time (keeps disk use small on the runner); the filtered state
# files are cached between runs.
# 'sh build_backbone.sh fetch' only downloads and filters the states.
# Needs: python3, osmium-tool, cc. Output: out/backbone/ (phone files: meta.json graphp.bin segp.bin
# shapes.bin names.bin tiles.bin tiles.idx places.json exits.bin exits.json chp.bin chedges.bin chid.bin; build side:
# graph.bin for portal tables).
set -e
cd "$(dirname "$0")/.."
python3 -I build/test_rules.py            # which roads and barriers a car may use
SRC=sources/backbone
OUT=out/backbone
mkdir -p "$SRC" "$OUT"
STATES="alabama arizona arkansas california colorado connecticut delaware district-of-columbia florida georgia idaho illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada new-hampshire new-jersey new-mexico new-york north-carolina north-dakota ohio oklahoma oregon pennsylvania rhode-island south-carolina south-dakota tennessee texas utah vermont virginia washington west-virginia wisconsin wyoming"
# Three states at a time (one download at a time took over 3 hours on the runner).
export SRC
echo $STATES | tr ' ' '\n' | xargs -P 3 -I{} sh scripts/fetch_state.sh {}
for s in $STATES; do [ -s "$SRC/$s-major.osm.pbf" ] || { echo "missing $s"; exit 1; }; done
[ "$1" = fetch ] && exit 0
osmium merge -O -o "$SRC/major.osh.pbf" "$SRC"/*-major.osm.pbf
osmium time-filter -O -o "$OUT/major.osm.pbf" "$SRC/major.osh.pbf"
rm -f "$SRC/major.osh.pbf"
python3 -I build/build_data.py --major "$OUT/major.osm.pbf" "$OUT"
# Speed limits (segp.bin carries them): OSM maxspeed, and Kentucky's official limits (KYTC) where they
# match, the same as the Kentucky map, so the sign doesn't change where a route joins the backbone.
python3 scripts/fetch_sources.py "$SRC" --kytc-only
python3 -I build/build_speeds.py "$OUT" --kytc "$SRC/kytc"
python3 -I build/build_exits.py "$OUT"
cc -O2 -o build/ch/ch build/ch/ch.c
build/ch/ch "$OUT/graph.bin" "$OUT/ch_edges.bin"
python3 -I build/build_graph_pages.py "$OUT"
python3 -I build/build_seg_pages.py "$OUT"
python3 -I build/order_segments.py "$OUT"
python3 -I build/ch/build_ch_pages.py "$OUT"
ls -l "$OUT"
