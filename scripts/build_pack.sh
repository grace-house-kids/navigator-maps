#!/bin/sh
# One state's map pack for Navigator: that state's OpenStreetMap extract, Census address ranges for
# all its counties, and the portal table onto the national backbone (release 'backbone').
#   sh scripts/build_pack.sh illinois        → out/illinois/ + manifest.json
# Needs: python3, osmium-tool, gh (for the backbone release). Kentucky's own pack (Kentucky + 100 km of
# its neighbours, with the backbone files) is build_all.sh.
set -e
cd "$(dirname "$0")/.."
S=$1
SRC=sources/$S
OUT=out/$S
mkdir -p "$OUT"
python3 scripts/fetch_sources.py "$SRC" --state "$S"
PBF="$SRC/osm/$S.osm.pbf"
python3 -I build/build_data.py "$PBF" "$OUT"
python3 -I build/build_graph_pages.py "$OUT"
python3 -I build/build_addresses.py "$PBF" "$OUT" --tiger "$SRC/tiger"
python3 -I build/build_speeds.py "$OUT"
python3 -I build/build_lanes.py "$OUT"
python3 -I build/build_exits.py "$OUT"
python3 -I build/build_pois.py "$PBF" "$OUT"
python3 -I build/build_seg_pages.py "$OUT"
python3 -I build/order_segments.py "$OUT"
python3 -I build/voice/remap_voice.py "$OUT" voice/voice-clips.json
BBR="$SRC/backbone-release"
rm -rf "$BBR"; mkdir -p "$BBR"
gh release download backbone -D "$BBR" -p graph.bin -p chid.bin -p meta.json
python3 -I build/ch/build_portals.py "$OUT" "$BBR"
rm -rf "$BBR" "$SRC/osm"
python3 scripts/make_manifest.py "$OUT" "$SRC/sources.json" --region "$S"
