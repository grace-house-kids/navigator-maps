#!/bin/sh
# One state's map pack for Navigator: that state's OpenStreetMap extract, Census address ranges for
# all its counties, and the portal table onto the national backbone (release 'backbone').
#   sh scripts/build_pack.sh illinois        → out/illinois/ + manifest.json
# Needs: python3, osmium-tool, gh (for the backbone release). Kentucky's own pack (Kentucky + 100 km of
# its neighbours, with the backbone files) is build_all.sh.
set -e
cd "$(dirname "$0")/.."
python3 -I build/test_rules.py            # which roads and barriers a car may use
S=$1
SRC=sources/$S
OUT=out/$S
mkdir -p "$OUT"
python3 scripts/fetch_sources.py "$SRC" --state "$S"
PBF="$SRC/osm/$S.osm.pbf"
if [ "$S" = alaska ]; then
  # The western Aleutians cross the date line (+172°): a map grid from -180° to +180° would be far too
  # big for the phone. Keep everything east of the date line (all but the outermost islands).
  osmium extract -O --bbox -179.99,51,-129,72 --strategy complete_ways -o "$SRC/osm/clip.osm.pbf" "$PBF"
  mv "$SRC/osm/clip.osm.pbf" "$PBF"
fi
python3 -I build/build_data.py "$PBF" "$OUT"
python3 -I build/build_graph_pages.py "$OUT"
python3 -I build/build_addresses.py "$PBF" "$OUT" --tiger "$SRC/tiger"
python3 -I build/build_speeds.py "$OUT"
python3 -I build/build_lanes.py "$OUT"
python3 -I build/build_exits.py "$OUT"
python3 -I build/build_pois.py "$PBF" "$OUT"
python3 -I build/build_seg_pages.py "$OUT"
python3 -I build/order_segments.py "$OUT"
python3 -I build/voice/remap_voice.py "$OUT" voice/voice-clips.json.gz
BBR="$SRC/backbone-release"
rm -rf "$BBR"; mkdir -p "$BBR"
gh release download backbone -D "$BBR" -p graph.bin -p chid.bin -p meta.json
python3 -I build/ch/build_portals.py "$OUT" "$BBR"
rm -rf "$BBR" "$SRC/osm"
python3 scripts/make_manifest.py "$OUT" "$SRC/sources.json" --region "$S"
