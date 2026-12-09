#!/bin/sh
# Full Kentucky map build for Navigator: fetch sources, build every file, write manifest.json.
# Needs: python3, osmium-tool. Output: out/kentucky/ (the files the phone downloads).
set -e
cd "$(dirname "$0")/.."
SRC=sources
OUT=out/kentucky
mkdir -p "$OUT"
python3 scripts/fetch_sources.py "$SRC"
python3 -I build/build_data.py "$SRC/kentucky.osm.pbf" "$OUT"
python3 -I build/build_addresses.py "$SRC/kentucky.osm.pbf" "$OUT" --tiger "$SRC/tiger"
python3 -I build/build_speeds.py "$OUT" --kytc "$SRC/kytc"
python3 -I build/build_lanes.py "$OUT"
python3 -I build/build_pois.py "$SRC/kentucky.osm.pbf" "$OUT"
python3 -I build/voice/remap_voice.py "$OUT" voice/voice-clips.json
python3 scripts/make_manifest.py "$OUT" "$SRC/sources.json"
