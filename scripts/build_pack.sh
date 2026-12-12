#!/bin/sh
# One state's map pack for Navigator and AcornMaps: the state plus about 30 miles (50 km) into its neighbours
# (build/state_band.py: people near a state line shop, see doctors and work across it), from the OpenStreetMap
# extracts of the state and those neighbours, Census address ranges for all the state's counties and the band's,
# and the portal table onto the national backbone (release 'backbone').
#   sh scripts/build_pack.sh illinois        → out/illinois/ + manifest.json
# Needs: python3, osmium-tool, gh (for the backbone release). Kentucky's own pack (Kentucky + 100 km of
# its neighbours, with the backbone files) is build_all.sh.
set -e
cd "$(dirname "$0")/.."
python3 -I build/test_rules.py            # which roads and barriers a car may use
S=$1
SRC=sources/$S
OUT=out/$S
BAND_KM=50
mkdir -p "$OUT" "$SRC"
# Census county centres say which neighbouring counties' address ranges the band needs (without them: the
# state's own counties only, and the band's addresses come from OpenStreetMap alone).
curl -4 -fsSL --retry 5 --retry-delay 20 -o "$SRC/counties.zip" \
  https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2025_Gazetteer/2025_Gaz_counties_national.zip \
  || { echo "county list unavailable: the state's own counties only"; rm -f "$SRC/counties.zip"; }
python3 -I build/state_band.py "$S" "$BAND_KM" "$SRC/band" "$SRC/counties.zip"
python3 scripts/fetch_sources.py "$SRC" --state "$S" --band "$SRC/band"
PBF="$SRC/osm/$S.osm.pbf"
if [ -s "$SRC/band/neighbours.txt" ]; then
  # The state and its neighbours' extracts (fetched on different dates: merge them as history and keep the newest
  # version of each object), then cut the state plus the band, as build_all.sh does for Kentucky.
  osmium merge -O -o "$SRC/states.osh.pbf" "$SRC"/osm/*.osm.pbf
  rm -f "$SRC"/osm/*.osm.pbf
  osmium time-filter -O -o "$SRC/states.osm.pbf" "$SRC/states.osh.pbf"
  rm -f "$SRC/states.osh.pbf"
  osmium extract -O --polygon "$SRC/band/band.poly" --strategy complete_ways -o "$PBF" "$SRC/states.osm.pbf"
  rm -f "$SRC/states.osm.pbf"
fi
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
