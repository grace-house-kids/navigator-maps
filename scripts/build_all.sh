#!/bin/sh
# Full Kentucky map build for Navigator: fetch sources, build every file, write manifest.json.
# Needs: python3, osmium-tool. Output: out/kentucky/ (the files the phone downloads).
set -e
cd "$(dirname "$0")/.."
SRC=sources
OUT=out/kentucky
mkdir -p "$OUT"
python3 scripts/fetch_sources.py "$SRC"
# Kentucky + ~100 km of its neighbours (see build/region.py): merge the state extracts, cut the region.
# Extracts can be from different days: merging keeps both versions of objects that changed in
# between, so treat the merge as a history file and keep the newest version of each object.
osmium merge -O -o "$SRC/states.osh.pbf" "$SRC"/osm/*.osm.pbf
osmium time-filter -O -o "$SRC/states.osm.pbf" "$SRC/states.osh.pbf"
rm -f "$SRC/states.osh.pbf"
osmium extract -O --polygon region/region.poly --strategy complete_ways -o "$SRC/region.osm.pbf" "$SRC/states.osm.pbf"
rm -f "$SRC/states.osm.pbf"
PBF="$SRC/region.osm.pbf"
python3 -I build/build_data.py "$PBF" "$OUT"
python3 -I build/build_graph_pages.py "$OUT"
python3 -I build/build_addresses.py "$PBF" "$OUT" --tiger "$SRC/tiger"
python3 -I build/build_speeds.py "$OUT" --kytc "$SRC/kytc"
python3 -I build/build_lanes.py "$OUT"
python3 -I build/build_pois.py "$PBF" "$OUT"
# Phone-side formats: per-segment records + shapes (paged), then renumber segments into map order so a
# route's segments share a few blocks (rewrites segp, shapes, graphp, tiles, lanes).
python3 -I build/build_seg_pages.py "$OUT"
python3 -I build/order_segments.py "$OUT"
python3 -I build/voice/remap_voice.py "$OUT" voice/voice-clips.json
python3 scripts/make_manifest.py "$OUT" "$SRC/sources.json"
